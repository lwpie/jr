// Exhaustive enumeration of ALL simple paths of a (junction) multigraph, one DFS per source node.
// Every DFS prefix is a simple path source->current node, so one DFS per source covers all targets.
// For each ordered pair (u,v) and each (first edge at u, last edge at v) it records the longest path
// and the number of paths.  No pruning, no cleverness: this is the reference the solver is checked against.
// usage: brute_all <graph.txt> <out.txt> [threads]
// graph.txt: "N M" + M lines "u v w" (edge id = line index).   out: lines "u v first_eid last_eid best count"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <thread>
#include <atomic>
#include <cstdint>
using namespace std;
typedef unsigned __int128 M128;
struct E { int to, w, id, slot; };          // slot = index of this edge in adj[to]
static int N, Mn;
static vector<vector<E>> G;
static const int MAXD = 8;
struct Cell { int best; unsigned long long cnt; };
struct Work {
    int src; int first;
    vector<Cell> T;                          // [v][first][last]
    unsigned long long visits = 0;
    inline Cell &at(int v, int f, int l) { return T[(v * MAXD + f) * MAXD + l]; }
    void dfs(int x, M128 vis, int len, int lastslot) {
        visits++;
        Cell &c = at(x, first, lastslot);
        if (len > c.best) c.best = len;
        c.cnt++;
        for (const E &e : G[x]) {
            if ((vis >> e.to) & 1) continue;
            dfs(e.to, vis | ((M128)1 << e.to), len + e.w, e.slot);
        }
    }
};
int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage\n"); return 1; }
    FILE *f = fopen(argv[1], "r"); if (!f) return 1;
    if (fscanf(f, "%d %d", &N, &Mn) != 2) return 1;
    if (N > 127) { fprintf(stderr, "too many nodes\n"); return 2; }
    G.assign(N, {});
    for (int i = 0; i < Mn; i++) {
        int a, b, w; if (fscanf(f, "%d %d %d", &a, &b, &w) != 3) return 1;
        if (a == b) continue;                // a loop edge can never be part of a simple path
        int sa = G[a].size(), sb = G[b].size();
        G[a].push_back({ b, w, i, sb }); G[b].push_back({ a, w, i, sa });
    }
    fclose(f);
    for (int i = 0; i < N; i++) if ((int)G[i].size() > MAXD) { fprintf(stderr, "degree too large\n"); return 2; }
    int Tn = argc > 3 ? atoi(argv[3]) : 8;
    vector<Work> W(N);
    atomic<int> next(0);
    vector<thread> th;
    for (int t = 0; t < Tn; t++) th.emplace_back([&]() {
        for (;;) {
            int u = next++; if (u >= N) break;
            Work &w = W[u]; w.src = u; w.T.assign((size_t)N * MAXD * MAXD, Cell{ -1, 0 });
            M128 vis = ((M128)1 << u);
            for (size_t k = 0; k < G[u].size(); k++) {
                const E &e = G[u][k];
                w.first = (int)k;
                w.dfs(e.to, vis | ((M128)1 << e.to), e.w, e.slot);
            }
        }
    });
    for (auto &t : th) t.join();
    f = fopen(argv[2], "w");
    unsigned long long tot = 0, vis = 0;
    for (int u = 0; u < N; u++) {
        vis += W[u].visits;
        for (int v = 0; v < N; v++) if (v != u)
            for (size_t a = 0; a < G[u].size(); a++) for (size_t b = 0; b < G[v].size(); b++) {
                Cell &c = W[u].at(v, (int)a, (int)b);
                if (c.cnt) { fprintf(f, "%d %d %d %d %d %llu\n", u, v, G[u][a].id, G[v][b].id, c.best, c.cnt); tot += c.cnt; }
            }
    }
    fclose(f);
    fprintf(stderr, "paths enumerated: %llu (dfs visits %llu)\n", tot, vis);
    return 0;
}
