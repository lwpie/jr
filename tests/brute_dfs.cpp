// Third, independent method for cross-validation: exhaustive DFS enumeration of
// every simple u-v path in G - F.  No DP, no state merging, no bound pruning.
//
//   brute_dfs <graph> <queries> <out.jsonl> <K> [prune=1] [threads=8]
//
// Output, one JSON object per query:
//   {"best":B,"count":"C","top":[K largest lengths, longest first, repeats kept],
//    "best_edges":[edge ids of one longest path, in order from u]}
// u == v -> best 0, count 1, top [0];  no path -> best -1, count 0, top [].
//
// prune=1 only cuts a branch when v is no longer reachable from the current
// node through unvisited nodes (cannot remove any u-v path, just dead ends).
// prune=0 is the plain DFS with no cut at all.
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <functional>
#include <queue>
#include <string>
#include <thread>
#include <vector>
using namespace std;

struct E {
    int to, id, w;
};

struct Solver {
    int n, v, K;
    bool prune;
    vector<vector<E>> adj;
    vector<char> vis;
    vector<int> stk, mark, cur, bestEdges;
    int stamp = 0;
    long long best = -1;
    unsigned long long count = 0;
    priority_queue<long long, vector<long long>, greater<long long>> heap;

    bool reach(int x) {
        // is v reachable from x through unvisited nodes (x itself is visited)?
        ++stamp;
        stk.clear();
        stk.push_back(x);
        mark[x] = stamp;
        while (!stk.empty()) {
            int y = stk.back();
            stk.pop_back();
            for (const E &e : adj[y]) {
                if (e.to == v) return true;
                if (vis[e.to] || mark[e.to] == stamp) continue;
                mark[e.to] = stamp;
                stk.push_back(e.to);
            }
        }
        return false;
    }

    void rec(int x, long long len) {
        if (prune && !reach(x)) return;
        for (const E &e : adj[x]) {
            if (vis[e.to]) continue;
            long long L = len + e.w;
            if (e.to == v) {
                count++;
                if (L > best) {
                    best = L;
                    bestEdges = cur;
                    bestEdges.push_back(e.id);
                }
                if (K > 0) {
                    if ((int)heap.size() < K) heap.push(L);
                    else if (L > heap.top()) heap.pop(), heap.push(L);
                }
                continue;
            }
            vis[e.to] = 1;
            cur.push_back(e.id);
            rec(e.to, L);
            cur.pop_back();
            vis[e.to] = 0;
        }
    }
};

int main(int argc, char **argv) {
    if (argc < 5) {
        fprintf(stderr, "usage: brute_dfs <graph> <queries> <out.jsonl> <K> [prune=1] [threads=8]\n");
        return 1;
    }
    ifstream gin(argv[1]);
    int n, m;
    gin >> n >> m;
    vector<int> eu(m), ev(m), ew(m);
    for (int i = 0; i < m; i++) gin >> eu[i] >> ev[i] >> ew[i];
    if (!gin) return 2;
    ifstream qin(argv[2]);
    long long q;
    qin >> q;
    vector<array<int, 4>> qs(q);
    for (auto &x : qs) qin >> x[0] >> x[1] >> x[2] >> x[3];
    if (!qin) return 3;
    int K = atoi(argv[4]);
    bool prune = argc > 5 ? atoi(argv[5]) != 0 : true;
    int threads = argc > 6 ? atoi(argv[6]) : 8;
    vector<string> lines(q);
    atomic<long long> next(0);
    vector<thread> th;
    for (int t = 0; t < threads; t++)
        th.emplace_back([&]() {
            while (true) {
                long long i = next.fetch_add(1);
                if (i >= q) break;
                int u = qs[i][0], v = qs[i][1], f1 = qs[i][2], f2 = qs[i][3];
                Solver s;
                s.n = n, s.v = v, s.K = K, s.prune = prune;
                vector<long long> top;
                if (u == v) {
                    s.best = 0, s.count = 1;
                    if (K > 0) top.push_back(0);
                } else {
                    s.adj.assign(n, {});
                    for (int e = 0; e < m; e++) {
                        if (e == f1 || e == f2) continue;
                        s.adj[eu[e]].push_back({ev[e], e, ew[e]});
                        s.adj[ev[e]].push_back({eu[e], e, ew[e]});
                    }
                    s.vis.assign(n, 0);
                    s.mark.assign(n, 0);
                    s.vis[u] = 1;
                    s.rec(u, 0);
                    while (!s.heap.empty()) top.push_back(s.heap.top()), s.heap.pop();
                    reverse(top.begin(), top.end());
                }
                string o = "{\"best\":" + to_string(s.best) + ",\"count\":\"" + to_string(s.count) + "\",\"top\":[";
                for (size_t j = 0; j < top.size(); j++) o += (j ? "," : "") + to_string(top[j]);
                o += "],\"best_edges\":[";
                for (size_t j = 0; j < s.bestEdges.size(); j++) o += (j ? "," : "") + to_string(s.bestEdges[j]);
                o += "]}";
                lines[i] = o;
            }
        });
    for (auto &x : th) x.join();
    FILE *f = fopen(argv[3], "w");
    if (!f) return 4;
    for (auto &l : lines) fprintf(f, "%s\n", l.c_str());
    fclose(f);
    return 0;
}
