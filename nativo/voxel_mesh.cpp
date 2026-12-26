// Malha do modo voxel. É a parte pesada de voxel_processing.py, que a chama por ctypes.
//
// Usa só uma interface C, sem nada do Python: o mesmo arquivo serve para qualquer versão dele.
// Para compilar, veja nativo/compilar.py.

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <new>
#include <thread>
#include <vector>

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace {

// Retângulo no plano perpendicular a um eixo (0 = z, 1 = y, 2 = x), em índices de voxel.
struct Quad {
    int32_t plane, u0, u1, v0, v1;
    int8_t axis;
    bool positive;      // A face olha para o sentido positivo do eixo
};

struct Mesh {
    std::vector<std::vector<Quad>> layers;
    std::vector<double> edges[3];       // Posição em px de cada fronteira de voxel
    int64_t count = 0;
};

// Divide as tarefas entre os núcleos. Devolve false se faltou memória em alguma.
template <class Task>
bool parallel(int64_t tasks, Task task) {
    const int64_t cores = std::max(1u, std::min(8u, std::thread::hardware_concurrency()));
    std::atomic<int64_t> next{0};
    std::atomic<bool> ok{true};
    auto work = [&] {
        try {
            for (int64_t i; ok && (i = next++) < tasks;) task(i);
        } catch (const std::bad_alloc &) {
            ok = false;
        }
    };
    std::vector<std::thread> threads;
    try {
        for (int64_t k = 1; k < std::min(cores, tasks); ++k) threads.emplace_back(work);
    } catch (...) {
        // Sem mais threads disponíveis: as que já existem fazem o trabalho
    }
    work();
    for (auto &thread : threads) thread.join();
    return ok;
}

// Lado da face entre dois voxels: 0 sem face, 1 sentido positivo, 2 negativo
inline uint8_t side(uint8_t before, uint8_t after) {
    return before == after ? 0 : before ? 1 : 2;
}

// Une as faces iguais de um plano em retângulos: primeiro na linha, depois entre linhas seguidas.
class RowMerger {
public:
    RowMerger(std::vector<Quad> &out, int8_t axis, bool merge) : out(out), axis(axis), merge(merge) {}

    void add_row(int32_t plane, int32_t row, const uint8_t *sides, int32_t width) {
        current.clear();
        size_t old = 0;
        for (int32_t u = 0; u < width;) {
            if (!sides[u]) {
                ++u;
                continue;
            }
            const int32_t start = u;
            const uint8_t value = sides[u++];
            while (merge && u < width && sides[u] == value) ++u;
            Quad quad{plane, start, u, row, row + 1, axis, value == 1};
            while (old < open.size() && open[old].u0 < start) out.push_back(open[old++]);
            if (merge && old < open.size() && open[old].u0 == start && open[old].u1 == u &&
                open[old].positive == quad.positive) {
                quad.v0 = open[old++].v0;
            }
            current.push_back(quad);
        }
        while (old < open.size()) out.push_back(open[old++]);
        open.swap(current);
    }

    void finish() {
        out.insert(out.end(), open.begin(), open.end());
        open.clear();
    }

private:
    std::vector<Quad> &out;
    std::vector<Quad> open, current;    // Retângulos que a próxima linha ainda pode aumentar
    int8_t axis;
    bool merge;
};

// Todas as faces de uma camada: as laterais dela e as que a separam da camada de antes.
// A camada depois da última só tem as de separação.
void layer_faces(const std::vector<uint8_t> &solid, int32_t z, int32_t nz, int32_t ny, int32_t nx,
                 bool merge, std::vector<Quad> &out) {
    const std::vector<uint8_t> empty(nx, 0);
    const int64_t size = int64_t(ny) * nx;
    auto row = [&](int32_t layer, int32_t y) {
        return layer < 0 || layer >= nz || y < 0 || y >= ny ? empty.data()
                                                           : solid.data() + layer * size + int64_t(y) * nx;
    };
    std::vector<uint8_t> sides(nx);

    RowMerger flat(out, 0, merge);
    for (int32_t y = 0; y < ny; ++y) {
        const uint8_t *before = row(z - 1, y), *after = row(z, y);
        for (int32_t x = 0; x < nx; ++x) sides[x] = side(before[x], after[x]);
        flat.add_row(z, y, sides.data(), nx);
    }
    flat.finish();
    if (z == nz) return;

    // Perpendiculares a y: uma linha só por plano, então a união é ao longo de x
    for (int32_t y = 0; y <= ny; ++y) {
        const uint8_t *before = row(z, y - 1), *after = row(z, y);
        for (int32_t x = 0; x < nx; ++x) sides[x] = side(before[x], after[x]);
        RowMerger along_x(out, 1, merge);
        along_x.add_row(y, z, sides.data(), nx);
        along_x.finish();
    }

    // Perpendiculares a x: a união é ao longo de y, com a imagem lida linha por linha
    std::vector<uint8_t> open(nx + 1, 0);
    std::vector<int32_t> start(nx + 1, 0);
    for (int32_t y = 0; y <= ny; ++y) {
        const uint8_t *line = row(z, y);
        for (int32_t x = 0; x <= nx; ++x) {
            const uint8_t now = side(x ? line[x - 1] : 0, x < nx ? line[x] : 0);
            if (now == open[x] && (merge || !now)) continue;
            if (open[x]) out.push_back({x, z, z + 1, start[x], y, 2, open[x] == 1});
            open[x] = now;
            start[x] = y;
        }
    }
}

}  // namespace

// Número de pixels com valor >= threshold em uma região de uma camada.
EXPORT int64_t rec3d_count(const uint8_t *pixels, int64_t stride, int64_t height, int64_t width, int32_t threshold) {
    int64_t total = 0;
    for (int64_t y = 0; y < height; ++y) {
        const uint8_t *line = pixels + y * stride;
        int32_t row = 0;
        for (int64_t x = 0; x < width; ++x) row += line[x] >= threshold;
        total += row;
    }
    return total;
}

// Monta as faces entre sólido e vazio.
//
// layers: ponteiro para o primeiro pixel do recorte em cada uma das nz camadas
// stride: bytes entre duas linhas da mesma camada
// ny, nx: tamanho do recorte em voxels; cada voxel usa o pixel do canto dele
// edges_*: nz + 1, ny + 1 e nx + 1 posições
// merge: une faces vizinhas iguais em retângulos
//
// Devolve a malha, a liberar com rec3d_mesh_free, ou nulo se faltou memória.
EXPORT void *rec3d_mesh_build(const uint8_t *const *layers, int64_t stride, int32_t nz, int32_t ny, int32_t nx,
                              int32_t resolution, int32_t threshold, int32_t merge, const double *edges_z,
                              const double *edges_y, const double *edges_x, int64_t *count) {
    Mesh *mesh = nullptr;
    try {
        mesh = new Mesh;
        mesh->edges[0].assign(edges_z, edges_z + nz + 1);
        mesh->edges[1].assign(edges_y, edges_y + ny + 1);
        mesh->edges[2].assign(edges_x, edges_x + nx + 1);
        mesh->layers.resize(size_t(nz) + 1);

        const int64_t size = int64_t(ny) * nx;
        std::vector<uint8_t> solid(size_t(nz * size));
        const bool ok = parallel(nz, [&](int64_t z) {
            uint8_t *out = solid.data() + z * size;
            for (int64_t y = 0; y < ny; ++y) {
                const uint8_t *line = layers[z] + y * resolution * stride;
                for (int64_t x = 0; x < nx; ++x) *out++ = line[x * resolution] >= threshold;
            }
        }) && parallel(int64_t(nz) + 1, [&](int64_t z) {
            layer_faces(solid, int32_t(z), nz, ny, nx, merge != 0, mesh->layers[size_t(z)]);
        });
        if (ok) {
            for (const auto &quads : mesh->layers) mesh->count += int64_t(quads.size());
            *count = mesh->count;
            return mesh;
        }
    } catch (const std::bad_alloc &) {
    }
    delete mesh;
    return nullptr;
}

// Escreve os 4 cantos de cada face em points: count x 4 x (x, y, z).
EXPORT void rec3d_mesh_points(const void *handle, float *points) {
    const Mesh &mesh = *static_cast<const Mesh *>(handle);
    std::vector<int64_t> offsets(mesh.layers.size() + 1, 0);
    for (size_t i = 0; i < mesh.layers.size(); ++i) offsets[i + 1] = offsets[i] + int64_t(mesh.layers[i].size());

    // Eixos u e v de cada retângulo, pela ordem em que layer_faces os cria
    static const int U[3] = {2, 2, 0}, V[3] = {1, 0, 1};
    // Com esses eixos, a ordem dos cantos já aponta para o sentido positivo?
    static const bool OUTWARD[3] = {true, false, false};

    parallel(int64_t(mesh.layers.size()), [&](int64_t i) {
        float *out = points + offsets[size_t(i)] * 12;
        for (const Quad &q : mesh.layers[size_t(i)]) {
            const int32_t us[4] = {q.u0, q.u1, q.u1, q.u0}, vs[4] = {q.v0, q.v0, q.v1, q.v1};
            const bool keep = q.positive == OUTWARD[q.axis];
            for (int k = 0; k < 4; ++k, out += 3) {
                const int corner = keep ? k : 3 - k;
                // Eixo a da máscara (z, y, x) corresponde à coluna 2 - a dos pontos (x, y, z)
                out[2 - q.axis] = float(mesh.edges[q.axis][size_t(q.plane)]);
                out[2 - U[q.axis]] = float(mesh.edges[U[q.axis]][size_t(us[corner])]);
                out[2 - V[q.axis]] = float(mesh.edges[V[q.axis]][size_t(vs[corner])]);
            }
        }
    });
}

EXPORT void rec3d_mesh_free(void *handle) { delete static_cast<Mesh *>(handle); }
