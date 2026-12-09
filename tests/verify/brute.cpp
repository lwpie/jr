// Independent brute-force verifier: enumerate ALL simple u-v paths by DFS.
// Per query the station graph is contracted (every degree-2 station except u and v is merged into
// a weighted edge), then a plain DFS with a "target still reachable" prune enumerates every path.
// usage: brute <graph.txt> <queries.txt> <out.txt> [threads] [max_dfs_nodes_per_query] [hist_out.txt hist_thr hist_top]
// hist_out: per query "u v len:count len:count ..." (descending length): every length >= hist_thr, and further
//           lengths until at least hist_top paths are covered -> exact length distribution of the longest routes
// graph.txt: "N M" + M lines "u v w";  queries.txt: lines "u v" (a leading count line is accepted)
// out: one line per query: "u v longest count dfs_nodes done(1/0)"
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <thread>
#include <atomic>
#include <algorithm>
#include <cstdint>
using namespace std;
typedef unsigned __int128 M128;
struct E { int to; int w; };
static int N, Mn;
static vector<vector<E>> G;

struct Res { long long longest; unsigned long long count; unsigned long long nodes; int done; vector<pair<int,unsigned long long>> top; };
static bool WANT_HIST = false; static long long HIST_THR = 0; static unsigned long long HIST_TOP = 0; static long long TOTAL_W = 0;

struct Ctx {
    int n; vector<vector<E>> g; vector<M128> adj; int tgt; long long best; unsigned long long cnt, nodes, budget; bool abort_; vector<unsigned long long> hist;
    bool reach(int from, M128 vis) {            // is tgt reachable from 'from' using unvisited nodes?
        M128 seen = ((M128)1 << from), fr = seen, T = ((M128)1 << tgt);
        while (fr) {
            M128 nx = 0;
            while (fr) {
                int lo; uint64_t l = (uint64_t)fr;
                if (l) lo = __builtin_ctzll(l); else lo = 64 + __builtin_ctzll((uint64_t)(fr >> 64));
                fr &= fr - 1;
                nx |= adj[lo];
            }
            nx &= ~vis; nx &= ~seen;
            if (nx & T) return true;
            seen |= nx; fr = nx;
        }
        return false;
    }
    void dfs(int x, M128 vis, long long len) {
        if (abort_) return;
        if (++nodes > budget) { abort_ = true; return; }
        if (x == tgt) { cnt++; if (len > best) best = len; if (WANT_HIST) hist[len]++; return; }
        for (const E &e : g[x]) {
            if ((vis >> e.to) & 1) continue;
            M128 v2 = vis | ((M128)1 << e.to);
            if (e.to != tgt && !reach(e.to, v2)) continue;
            dfs(e.to, v2, len + e.w);
        }
    }
};

static Res solve(int u, int v, unsigned long long budget) {
    Res r{ -1, 0, 0, 1, {} };
    if (u == v) { r.longest = 0; r.count = 1; return r; }
    // contraction: keep nodes with degree != 2, plus u and v
    vector<int> id(N, -1); int n = 0;
    for (int i = 0; i < N; i++) if ((int)G[i].size() != 2 || i == u || i == v) id[i] = n++;
    if (n > 127) { fprintf(stderr, "too many kept nodes %d\n", n); exit(2); }
    Ctx c; c.n = n; c.g.assign(n, {}); c.adj.assign(n, 0);
    for (int i = 0; i < N; i++) if (id[i] >= 0) {
        for (const E &e0 : G[i]) {             // walk each chain leaving i
            int prev = i, cur = e0.to; long long w = e0.w;
            while (id[cur] < 0) {
                const E &a = G[cur][0], &b = G[cur][1];
                const E &nx = (a.to != prev) ? a : b;
                // (a degree-2 node whose two edges go to the same neighbour cannot exist: no multi-edges)
                prev = cur; w += nx.w; cur = nx.to;
            }
            if (cur == i) continue;            // loop chain: useless for a simple path
            c.g[id[i]].push_back({ id[cur], (int)w });   // each chain is added once from each end
            c.adj[id[i]] |= ((M128)1 << id[cur]);
        }
    }
    c.tgt = id[v]; c.best = -1; c.cnt = 0; c.nodes = 0; c.budget = budget; c.abort_ = false;
    if (WANT_HIST) c.hist.assign(TOTAL_W + 1, 0);
    M128 vis = ((M128)1 << id[u]);
    if (c.reach(id[u], vis)) c.dfs(id[u], vis, 0);
    if (WANT_HIST) { unsigned long long cum = 0; for (long long L = c.best; L >= 0; L--) { if (L < HIST_THR && cum >= HIST_TOP) break; if (c.hist[L]) { r.top.push_back({ (int)L, c.hist[L] }); cum += c.hist[L]; } } }
    r.longest = c.best; r.count = c.cnt; r.nodes = c.nodes; r.done = c.abort_ ? 0 : 1;
    return r;
}

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage\n"); return 1; }
    FILE *f = fopen(argv[1], "r"); if (!f) return 1;
    if (fscanf(f, "%d %d", &N, &Mn) != 2) return 1;
    G.assign(N, {});
    for (int i = 0; i < Mn; i++) { int a, b, w; if (fscanf(f, "%d %d %d", &a, &b, &w) != 3) return 1; G[a].push_back({ b, w }); G[b].push_back({ a, w }); TOTAL_W += w; }
    fclose(f);
    vector<pair<int,int>> Q;
    f = fopen(argv[2], "r"); if (!f) return 1;
    { char line[256]; while (fgets(line, sizeof line, f)) { int a, b; int k = sscanf(line, "%d %d", &a, &b); if (k == 2) Q.push_back({ a, b }); } }
    fclose(f);
    int T = argc > 4 ? atoi(argv[4]) : 8;
    unsigned long long budget = argc > 5 ? strtoull(argv[5], 0, 10) : 4000000000ULL;
    if (argc > 8) { WANT_HIST = true; HIST_THR = atoll(argv[7]); HIST_TOP = strtoull(argv[8], 0, 10); }
    vector<Res> R(Q.size());
    atomic<size_t> next(0);
    vector<thread> th;
    for (int t = 0; t < T; t++) th.emplace_back([&]() { for (;;) { size_t i = next++; if (i >= Q.size()) break; R[i] = solve(Q[i].first, Q[i].second, budget); } });
    for (auto &t : th) t.join();
    f = fopen(argv[3], "w");
    for (size_t i = 0; i < Q.size(); i++) fprintf(f, "%d %d %lld %llu %llu %d\n", Q[i].first, Q[i].second, R[i].longest, R[i].count, R[i].nodes, R[i].done);
    fclose(f);
    if (WANT_HIST) { f = fopen(argv[6], "w"); for (size_t i = 0; i < Q.size(); i++) { fprintf(f, "%d %d", Q[i].first, Q[i].second); for (auto &p : R[i].top) fprintf(f, " %d:%llu", p.first, p.second); fprintf(f, "\n"); } fclose(f); }
    return 0;
}
