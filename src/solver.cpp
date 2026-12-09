// Frontier-based DP (Simpath / ZDD "mate" DP) for longest simple u-v paths
// in an undirected weighted multigraph, with up to 2 forbidden edges per query.
//
//   solver bulk  <graph> <queries> <out>            [threads=8]
//   solver kbest <graph> <queries> <out.jsonl> <K>  [threads=8]
//   solver info  <graph>
//
// Build: g++ -O2 -std=c++17 -pthread -o build/solver src/solver.cpp
#include <algorithm>
#include <atomic>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <queue>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
using namespace std;

typedef unsigned __int128 u128;
typedef unsigned long long u64;

// ---------------------------------------------------------------- state key
// Each frontier slot holds 5 bits:
//   0 = FREE, 1 = SAT, 2 = S* (fragment end whose other end is virtual S*),
//   3 = T*, 4+s = fragment end whose other end is the node in slot s.
static const int MAXSLOTS = 24;
static const int FREE = 0, SAT = 1, SSTAR = 2, TSTAR = 3;

static inline int getv(u128 k, int s) { return (int)((k >> (5 * s)) & 31); }
static inline u128 setv(u128 k, int s, int v) {
    k &= ~((u128)31 << (5 * s));
    k |= (u128)v << (5 * s);
    return k;
}
static u128 ENDMASK;  // bits 1..4 of every slot: nonzero iff some slot >= 2

static inline u64 hashKey(u128 k) {
    u64 lo = (u64)k, hi = (u64)(k >> 64);
    u64 h = lo * 0x9E3779B97F4A7C15ULL ^ (hi + 0x632BE59BD9B4E019ULL) * 0xC2B2AE3D27D4EB4FULL;
    h ^= h >> 31;
    h *= 0xD6E8FEB86659FD93ULL;
    h ^= h >> 32;
    return h;
}

// Dense open-addressing hash table: keys stored densely, index table maps.
struct Table {
    vector<u128> keys;
    vector<int> vals;
    vector<uint32_t> idx;  // 0 = empty, else dense index + 1
    size_t cap = 0;
    u64 mask = 0;
    void reset(size_t expect) {
        keys.clear();
        vals.clear();
        size_t c = 64;
        while (c < expect * 2) c <<= 1;
        if (idx.size() < c) idx.resize(c);
        cap = c;
        mask = c - 1;
        memset(idx.data(), 0, c * sizeof(uint32_t));
    }
    void grow() {
        size_t c = cap * 2;
        if (idx.size() < c) idx.resize(c);
        cap = c;
        mask = c - 1;
        memset(idx.data(), 0, c * sizeof(uint32_t));
        for (size_t i = 0; i < keys.size(); i++) {
            u64 h = hashKey(keys[i]) & mask;
            while (idx[h]) h = (h + 1) & mask;
            idx[h] = (uint32_t)(i + 1);
        }
    }
    // returns dense index; inserted=true if new (val set to v)
    inline int findOrInsert(u128 k, int v, bool &inserted) {
        if ((keys.size() + 1) * 2 > cap) grow();
        u64 h = hashKey(k) & mask;
        while (true) {
            uint32_t j = idx[h];
            if (!j) {
                keys.push_back(k);
                vals.push_back(v);
                idx[h] = (uint32_t)keys.size();
                inserted = true;
                return (int)keys.size() - 1;
            }
            if (keys[j - 1] == k) {
                inserted = false;
                return (int)j - 1;
            }
            h = (h + 1) & mask;
        }
    }
    inline void insertMax(u128 k, int v) {
        bool ins;
        int i = findOrInsert(k, v, ins);
        if (!ins && vals[i] < v) vals[i] = v;
    }
    size_t size() const { return keys.size(); }
};

// ---------------------------------------------------------------- graph
struct Graph {
    int n = 0, m = 0;
    vector<int> eu, ev, ew;
    vector<vector<int>> inc;  // incident edge ids
};

static Graph readGraph(const string &path) {
    Graph g;
    ifstream in(path);
    if (!in) {
        fprintf(stderr, "cannot open graph %s\n", path.c_str());
        exit(1);
    }
    in >> g.n >> g.m;
    if (!in || g.n < 0 || g.m < 0) {
        fprintf(stderr, "bad graph header in %s\n", path.c_str());
        exit(1);
    }
    g.eu.resize(g.m);
    g.ev.resize(g.m);
    g.ew.resize(g.m);
    g.inc.assign(g.n, {});
    long long wsum = 0;
    for (int i = 0; i < g.m; i++) {
        in >> g.eu[i] >> g.ev[i] >> g.ew[i];
        if (!in) {
            fprintf(stderr, "graph %s: edge %d missing or malformed\n", path.c_str(), i);
            exit(1);
        }
        if (g.eu[i] < 0 || g.eu[i] >= g.n || g.ev[i] < 0 || g.ev[i] >= g.n) {
            fprintf(stderr, "edge %d: node id out of range\n", i);
            exit(1);
        }
        if (g.eu[i] == g.ev[i]) {
            fprintf(stderr, "self-loop at edge %d not supported\n", i);
            exit(1);
        }
        // The DP relies on positive weights ("best > 0" means a path was found)
        // and keeps path lengths in int.
        if (g.ew[i] <= 0) {
            fprintf(stderr, "edge %d: weight must be a positive integer\n", i);
            exit(1);
        }
        wsum += g.ew[i];
        g.inc[g.eu[i]].push_back(i);
        g.inc[g.ev[i]].push_back(i);
    }
    if (wsum > INT_MAX / 4) {
        fprintf(stderr, "total edge weight %lld too large for int path lengths\n", wsum);
        exit(1);
    }
    return g;
}

// ---------------------------------------------------------------- plan
struct Plan {
    int M = 0, N = 0, nslots = 0, maxw = 0;
    vector<int> order;                // step -> edge id
    vector<int> na, nb, sa, sb;       // per step: endpoints and their slots
    vector<char> enA, enB, lvA, lvB;  // per step: endpoint enters / leaves
    vector<int> enterStep, leaveStep; // per node (M if never)
    vector<vector<pair<int, int>>> active;  // layer L (after L steps): (slot,node)
    vector<int> widthAt;              // per step: frontier size while processing
};

// Evaluate an edge order: returns max width and cost estimate.
static void evalOrder(const Graph &g, const vector<int> &ord, int &maxw, double &cost) {
    vector<int> rem(g.n);
    for (int x = 0; x < g.n; x++) rem[x] = (int)g.inc[x].size();
    vector<char> in(g.n, 0);
    int fr = 0;
    maxw = 0;
    cost = 0;
    for (int e : ord) {
        int a = g.eu[e], b = g.ev[e];
        if (!in[a]) in[a] = 1, fr++;
        if (!in[b]) in[b] = 1, fr++;
        maxw = max(maxw, fr);
        cost += pow(3.0, fr);
        if (--rem[a] == 0) fr--;
        if (--rem[b] == 0) fr--;
    }
}

static vector<int> edgesFromVertexOrder(const Graph &g, const vector<int> &vo) {
    vector<int> pos(g.n, -1);
    for (int i = 0; i < (int)vo.size(); i++) pos[vo[i]] = i;
    vector<int> ord;
    for (int i = 0; i < (int)vo.size(); i++) {
        int x = vo[i];
        vector<pair<int, int>> es;
        for (int e : g.inc[x]) {
            int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
            if (pos[y] < i) es.push_back({pos[y], e});
        }
        sort(es.begin(), es.end());
        for (auto &p : es) ord.push_back(p.second);
    }
    return ord;
}

static vector<int> bfsOrder(const Graph &g, int s) {
    vector<int> vo;
    vector<char> seen(g.n, 0);
    for (int start = 0; start <= g.n; start++) {
        int r = (start == 0) ? s : start - 1;
        if (seen[r]) continue;
        seen[r] = 1;
        size_t h = vo.size();
        vo.push_back(r);
        while (h < vo.size()) {
            int x = vo[h++];
            vector<int> nb;
            for (int e : g.inc[x]) nb.push_back(g.eu[e] == x ? g.ev[e] : g.eu[e]);
            sort(nb.begin(), nb.end());
            for (int y : nb)
                if (!seen[y]) seen[y] = 1, vo.push_back(y);
        }
    }
    return vo;
}

// Greedy min-frontier vertex order; rng==nullptr -> deterministic tie-break by id
static vector<int> greedyOrder(const Graph &g, int s, mt19937 *rng) {
    int n = g.n;
    vector<int> rem(n), vo;
    for (int x = 0; x < n; x++) rem[x] = (int)g.inc[x].size();
    vector<char> added(n, 0), adj(n, 0);
    int fr = 0;
    auto add = [&](int x) {
        added[x] = 1;
        vo.push_back(x);
        for (int e : g.inc[x]) {
            int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
            if (added[y]) {
                rem[x]--;
                if (--rem[y] == 0) fr--;
            } else
                adj[y] = 1;
        }
        if (rem[x] > 0) fr++;
    };
    add(s);
    while ((int)vo.size() < n) {
        int best = -1;
        long long bestScore = LLONG_MAX;
        bool anyAdj = false;
        for (int x = 0; x < n; x++)
            if (!added[x] && adj[x]) anyAdj = true;
        for (int x = 0; x < n; x++) {
            if (added[x] || (anyAdj && !adj[x])) continue;
            int leave = 0, con = 0;
            // count edges to added nodes and how many added nodes drop to 0
            for (int e : g.inc[x]) {
                int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
                if (added[y]) con++;
            }
            // nodes y that would leave: rem[y] == number of edges y-x
            for (int e : g.inc[x]) {
                int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
                if (!added[y]) continue;
                int cnt = 0;
                for (int f : g.inc[y]) {
                    int z = g.eu[f] == y ? g.ev[f] : g.eu[f];
                    if (z == x) cnt++;
                }
                // avoid double counting for parallel edges: count only at first edge
                bool first = true;
                for (int f : g.inc[x]) {
                    if (f == e) break;
                    int z = g.eu[f] == x ? g.ev[f] : g.eu[f];
                    if (z == y) first = false;
                }
                if (first && rem[y] == cnt) leave++;
            }
            int newfr = fr - leave + (((int)g.inc[x].size() - con) > 0 ? 1 : 0);
            long long score = (long long)newfr * 1000000LL + (100 - con) * 1000LL;
            score += rng ? (long long)((*rng)() % 1000) : x;
            if (score < bestScore) bestScore = score, best = x;
        }
        add(best);
    }
    return vo;
}

static Plan buildPlan(const Graph &g, const vector<int> &ord) {
    Plan p;
    p.M = g.m;
    p.N = g.n;
    p.order = ord;
    int M = g.m;
    p.na.resize(M), p.nb.resize(M), p.sa.resize(M), p.sb.resize(M);
    p.enA.resize(M), p.enB.resize(M), p.lvA.resize(M), p.lvB.resize(M);
    p.enterStep.assign(g.n, M);
    p.leaveStep.assign(g.n, M);
    p.widthAt.resize(M);
    vector<int> rem(g.n);
    for (int x = 0; x < g.n; x++) rem[x] = (int)g.inc[x].size();
    vector<int> slotOf(g.n, -1);
    // One entry per node plus a sentinel: the frontier never holds more than
    // g.n nodes, so the free-slot scan below always stops inside the array.
    // (A fixed MAXSLOTS + 64 was overrun by frontiers wider than 88, before
    // the "frontier too wide" check in choosePlan could fire.)
    const int nslotCap = g.n + 1;
    vector<int> slotNode(nslotCap, -1);
    p.active.assign(M + 1, {});
    int fr = 0;
    for (int i = 0; i < M; i++) {
        int e = ord[i], a = g.eu[e], b = g.ev[e];
        p.na[i] = a, p.nb[i] = b;
        int ends[2] = {a, b};
        for (int t = 0; t < 2; t++) {
            int x = ends[t];
            bool enter = slotOf[x] < 0;
            if (enter) {
                int s = 0;
                while (slotNode[s] >= 0) s++;
                slotOf[x] = s;
                slotNode[s] = x;
                p.enterStep[x] = i;
                p.nslots = max(p.nslots, s + 1);
                fr++;
            }
            (t == 0 ? p.enA : p.enB)[i] = enter;
        }
        p.sa[i] = slotOf[a], p.sb[i] = slotOf[b];
        p.widthAt[i] = fr;
        p.maxw = max(p.maxw, fr);
        for (int t = 0; t < 2; t++) {
            int x = ends[t];
            bool leave = (--rem[x] == 0);
            (t == 0 ? p.lvA : p.lvB)[i] = leave;
        }
        for (int t = 0; t < 2; t++) {
            int x = ends[t];
            if (rem[x] == 0 && slotOf[x] >= 0) {
                slotNode[slotOf[x]] = -1;
                slotOf[x] = -1;
                p.leaveStep[x] = i;
                fr--;
            }
        }
        for (int s = 0; s < nslotCap; s++)
            if (slotNode[s] >= 0) p.active[i + 1].push_back({s, slotNode[s]});
    }
    return p;
}

static Plan choosePlan(const Graph &g) {
    vector<int> bestOrd;
    int bestW = INT_MAX;
    double bestC = 1e300;
    auto consider = [&](const vector<int> &vo) {
        vector<int> ord = edgesFromVertexOrder(g, vo);
        int w;
        double c;
        evalOrder(g, ord, w, c);
        if (w < bestW || (w == bestW && c < bestC)) bestW = w, bestC = c, bestOrd = ord;
    };
    mt19937 rng(12345);
    for (int s = 0; s < g.n; s++) {
        consider(bfsOrder(g, s));
        consider(greedyOrder(g, s, nullptr));
        for (int r = 0; r < 12; r++) consider(greedyOrder(g, s, &rng));
    }
    if (g.m == 0) bestOrd.clear();
    Plan p = buildPlan(g, bestOrd);
    if (p.nslots > MAXSLOTS) {
        fprintf(stderr, "frontier too wide (%d slots > %d)\n", p.nslots, MAXSLOTS);
        exit(1);
    }
    fprintf(stderr, "edge order chosen: max frontier width %d (slots %d)\n", p.maxw, p.nslots);
    return p;
}

// ---------------------------------------------------------------- queries
struct Query {
    int u, v, f1, f2;
};

// Query line: "u v f1 f2"; a forbidden edge id < 0 means "none".
// Malformed input is an error: a short file used to yield silent "0 0 0 0"
// queries (answer 0) and an out-of-range node id crashed.
static vector<Query> readQueries(const string &path, const Graph &g) {
    ifstream in(path);
    if (!in) {
        fprintf(stderr, "cannot open queries %s\n", path.c_str());
        exit(1);
    }
    long long q;
    in >> q;
    if (!in || q < 0) {
        fprintf(stderr, "bad query count in %s\n", path.c_str());
        exit(1);
    }
    vector<Query> qs(q);
    for (long long i = 0; i < q; i++) {
        Query &x = qs[i];
        in >> x.u >> x.v >> x.f1 >> x.f2;
        if (!in) {
            fprintf(stderr, "queries %s: query %lld missing or malformed\n", path.c_str(), i);
            exit(1);
        }
        if (x.u < 0 || x.u >= g.n || x.v < 0 || x.v >= g.n) {
            fprintf(stderr, "query %lld: node id out of range\n", i);
            exit(1);
        }
        if (x.f1 >= g.m || x.f2 >= g.m) {
            fprintf(stderr, "query %lld: forbidden edge id out of range\n", i);
            exit(1);
        }
    }
    return qs;
}

// Per-query preprocessing: allowed[e] (not forbidden and can lie on a simple u-v path
// by the cheap "dead tree" test), and reachability.
struct QPrep {
    vector<char> allowed;
    bool reachable;
};

static QPrep prepQuery(const Graph &g, const Query &q) {
    QPrep r;
    r.allowed.assign(g.m, 1);
    if (q.f1 >= 0 && q.f1 < g.m) r.allowed[q.f1] = 0;
    if (q.f2 >= 0 && q.f2 < g.m) r.allowed[q.f2] = 0;
    // Remove non-terminal vertices with <= 1 distinct allowed neighbour, repeatedly.
    vector<char> removed(g.n, 0);
    auto distinctNb = [&](int x) {
        int first = -1;
        for (int e : g.inc[x]) {
            if (!r.allowed[e]) continue;
            int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
            if (first < 0) first = y;
            else if (y != first) return 2;
        }
        return first < 0 ? 0 : 1;
    };
    vector<int> st;
    for (int x = 0; x < g.n; x++)
        if (x != q.u && x != q.v && distinctNb(x) <= 1) st.push_back(x);
    while (!st.empty()) {
        int x = st.back();
        st.pop_back();
        if (removed[x]) continue;
        removed[x] = 1;
        for (int e : g.inc[x]) {
            if (!r.allowed[e]) continue;
            r.allowed[e] = 0;
            int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
            if (y != q.u && y != q.v && !removed[y] && distinctNb(y) <= 1) st.push_back(y);
        }
    }
    // reachability u -> v over allowed edges
    vector<char> seen(g.n, 0);
    vector<int> bfs = {q.u};
    seen[q.u] = 1;
    for (size_t h = 0; h < bfs.size(); h++) {
        int x = bfs[h];
        for (int e : g.inc[x]) {
            if (!r.allowed[e]) continue;
            int y = g.eu[e] == x ? g.ev[e] : g.eu[e];
            if (!seen[y]) seen[y] = 1, bfs.push_back(y);
        }
    }
    r.reachable = seen[q.v];
    return r;
}

// Transition kernel. Given state k (layer i, before step i), apply entering
// marks, then produce skip child and take child.
// Returns flags: bit0 skip valid (ks), bit1 take valid non-complete (kt),
// bit2 take completes.
struct Stepper {
    const Plan &p;
    int u, v;
    Stepper(const Plan &p_, int u_, int v_) : p(p_), u(u_), v(v_) {}
    inline u128 enter(u128 k, int i) const {
        if (p.enA[i]) {
            int a = p.na[i];
            if (a == u) k = setv(k, p.sa[i], SSTAR);
            else if (a == v) k = setv(k, p.sa[i], TSTAR);
        }
        if (p.enB[i]) {
            int b = p.nb[i];
            if (b == u) k = setv(k, p.sb[i], SSTAR);
            else if (b == v) k = setv(k, p.sb[i], TSTAR);
        }
        return k;
    }
    inline bool leave(u128 &k, int i) const {
        if (p.lvA[i]) {
            if (getv(k, p.sa[i]) >= 2) return false;
            k = setv(k, p.sa[i], 0);
        }
        if (p.lvB[i]) {
            if (getv(k, p.sb[i]) >= 2) return false;
            k = setv(k, p.sb[i], 0);
        }
        return true;
    }
    // k already entered. returns 0 = not allowed, 1 = ok (kt set), 2 = complete
    inline int take(u128 k, int i, u128 &kt) const {
        int sa = p.sa[i], sb = p.sb[i];
        int va = getv(k, sa), vb = getv(k, sb);
        if (va == SAT || vb == SAT) return 0;
        if (va == 4 + sb) return 0;  // same fragment -> cycle
        int fa = va == FREE ? 4 + sa : va;
        int fb = vb == FREE ? 4 + sb : vb;
        if ((fa == SSTAR && fb == TSTAR) || (fa == TSTAR && fb == SSTAR)) {
            u128 c = setv(setv(k, sa, SAT), sb, SAT);
            if (c & ENDMASK) return 0;
            return 2;
        }
        u128 n = k;
        if (va != FREE) n = setv(n, sa, SAT);
        if (vb != FREE) n = setv(n, sb, SAT);
        if (fa >= 4) n = setv(n, fa - 4, fb);
        if (fb >= 4) n = setv(n, fb - 4, fa);
        if (!leave(n, i)) return 0;
        kt = n;
        return 1;
    }
};

// ---------------------------------------------------------------- bulk
struct BulkWorker {
    const Graph &g;
    const Plan &p;
    Table cur, nxt;
    vector<long long> C;        // per layer constant (doubled units)
    vector<int> cOff;           // per layer offset into cF/cE
    vector<int> cF, cE;         // per active slot contributions
    vector<int> t1, t2;
    BulkWorker(const Graph &g_, const Plan &p_) : g(g_), p(p_) {}

    void prepBounds(const Query &q, const vector<char> &allowed) {
        int M = p.M;
        C.assign(M + 1, 0);
        cOff.assign(M + 2, 0);
        for (int L = 0; L <= M; L++) cOff[L + 1] = cOff[L] + (int)p.active[L].size();
        cF.assign(cOff[M + 1], 0);
        cE.assign(cOff[M + 1], 0);
        t1.assign(g.n, 0);
        t2.assign(g.n, 0);
        for (int L = M; L >= 0; L--) {
            if (L < M) {
                int e = p.order[L];
                if (allowed[e]) {
                    int w = g.ew[e];
                    for (int x : {g.eu[e], g.ev[e]}) {
                        if (w > t1[x]) t2[x] = t1[x], t1[x] = w;
                        else if (w > t2[x]) t2[x] = w;
                    }
                }
            }
            long long c = 0;
            for (int x = 0; x < g.n; x++) {
                if (p.enterStep[x] >= L) {  // not yet entered at layer L
                    if (x == q.u || x == q.v) c += t1[x];
                    else c += t1[x] + t2[x];
                }
            }
            C[L] = c;
            const auto &act = p.active[L];
            for (int k = 0; k < (int)act.size(); k++) {
                int x = act[k].second;
                cF[cOff[L] + k] = t1[x] + t2[x];
                cE[cOff[L] + k] = t1[x];
            }
        }
    }

    inline long long bound2(u128 k, int L) const {
        long long s = C[L];
        const auto &act = p.active[L];
        int off = cOff[L];
        for (int j = 0; j < (int)act.size(); j++) {
            int v = getv(k, act[j].first);
            if (v == FREE) s += cF[off + j];
            else if (v >= 2) s += cE[off + j];
        }
        return s;
    }

    long long solve(const Query &q) {
        if (q.u == q.v) return 0;
        QPrep qp = prepQuery(g, q);
        if (!qp.reachable) return -1;
        prepBounds(q, qp.allowed);
        Stepper st(p, q.u, q.v);
        long long best = 0;  // any valid path has positive weight
        cur.reset(16);
        bool ins;
        cur.findOrInsert(0, 0, ins);
        for (int i = 0; i < p.M; i++) {
            int e = p.order[i];
            bool allow = qp.allowed[e];
            int w = g.ew[e];
            nxt.reset(cur.size() * 2 + 8);
            for (size_t j = 0; j < cur.size(); j++) {
                u128 k = st.enter(cur.keys[j], i);
                int val = cur.vals[j];
                u128 ks = k;
                if (st.leave(ks, i)) {
                    if (2LL * val + bound2(ks, i + 1) > 2 * best) nxt.insertMax(ks, val);
                }
                if (allow) {
                    u128 kt;
                    int r = st.take(k, i, kt);
                    if (r == 2) {
                        if (val + w > best) best = val + w;
                    } else if (r == 1) {
                        int nv = val + w;
                        if (2LL * nv + bound2(kt, i + 1) > 2 * best) nxt.insertMax(kt, nv);
                    }
                }
            }
            swap(cur, nxt);
            if (cur.size() == 0) break;
        }
        return best > 0 ? best : -1;
    }
};

// ---------------------------------------------------------------- kbest
static string u128str(u128 x) {
    if (x == 0) return "0";
    string s;
    while (x) s += char('0' + (int)(x % 10)), x /= 10;
    reverse(s.begin(), s.end());
    return s;
}

// Path counts saturate at 2^128 - 1 instead of wrapping around.
static inline u128 satAdd(u128 a, u128 b) {
    u128 c = a + b;
    return c < a ? ~(u128)0 : c;
}

struct KPath {
    long long len;
    vector<int> edges, nodes;
};

struct KbestWorker {
    const Graph &g;
    const Plan &p;
    Table tab;
    KbestWorker(const Graph &g_, const Plan &p_) : g(g_), p(p_) {}

    // returns count, fills paths
    u128 solve(const Query &q, int K, vector<KPath> &out) {
        out.clear();
        if (q.u == q.v) {
            if (K > 0) out.push_back({0, {}, {q.u}});
            return 1;
        }
        QPrep qp = prepQuery(g, q);
        if (!qp.reachable) return 0;
        Stepper st(p, q.u, q.v);
        int M = p.M;
        const int NONE = -1, COMPLETE = -2;
        // per layer: keys, skip child, take child
        vector<vector<u128>> keys(M + 1);
        vector<vector<int>> sk(M), tk(M);
        keys[0].push_back(0);
        for (int i = 0; i < M; i++) {
            int e = p.order[i];
            bool allow = qp.allowed[e];
            tab.reset(keys[i].size() * 2 + 8);
            size_t n = keys[i].size();
            sk[i].assign(n, NONE);
            tk[i].assign(n, NONE);
            bool ins;
            for (size_t j = 0; j < n; j++) {
                u128 k = st.enter(keys[i][j], i);
                u128 ks = k;
                if (st.leave(ks, i)) sk[i][j] = tab.findOrInsert(ks, 0, ins);
                if (allow) {
                    u128 kt;
                    int r = st.take(k, i, kt);
                    if (r == 2) tk[i][j] = COMPLETE;
                    else if (r == 1) tk[i][j] = tab.findOrInsert(kt, 0, ins);
                }
            }
            keys[i + 1].swap(tab.keys);
            vector<u128>().swap(keys[i]);  // keys of layer i no longer needed
        }
        // backward: best-to-go and count-to-go
        const long long NEG = LLONG_MIN / 4;
        vector<vector<long long>> bestTo(M + 1);
        vector<vector<u128>> cntTo(M + 1);
        bestTo[M].assign(keys[M].size(), NEG);
        cntTo[M].assign(keys[M].size(), 0);
        for (int i = M - 1; i >= 0; i--) {
            size_t n = sk[i].size();
            bestTo[i].assign(n, NEG);
            cntTo[i].assign(n, 0);
            int w = g.ew[p.order[i]];
            for (size_t j = 0; j < n; j++) {
                long long b = NEG;
                u128 c = 0;
                if (sk[i][j] >= 0) {
                    b = max(b, bestTo[i + 1][sk[i][j]]);
                    c = satAdd(c, cntTo[i + 1][sk[i][j]]);
                }
                if (tk[i][j] == COMPLETE) {
                    b = max(b, (long long)w);
                    c = satAdd(c, 1);
                } else if (tk[i][j] >= 0) {
                    long long bb = bestTo[i + 1][tk[i][j]];
                    if (bb > NEG) b = max(b, bb + w);
                    c = satAdd(c, cntTo[i + 1][tk[i][j]]);
                }
                bestTo[i][j] = b;
                cntTo[i][j] = c;
            }
            vector<u128>().swap(cntTo[i + 1]);
        }
        u128 total = cntTo[0][0];
        if (bestTo[0][0] == NEG || K <= 0) return total;
        // best-first enumeration of the K longest root->complete trajectories
        struct Dec {
            int parent, edge;
        };
        vector<Dec> pool;
        struct Item {
            long long pri, pre;
            int layer, idx, dec;  // layer==-1 -> complete
            long long seq;
        };
        auto cmp = [](const Item &a, const Item &b) {
            if (a.pri != b.pri) return a.pri < b.pri;
            return a.seq > b.seq;
        };
        priority_queue<Item, vector<Item>, decltype(cmp)> pq(cmp);
        long long seq = 0;
        pq.push({bestTo[0][0], 0, 0, 0, -1, seq++});
        while (!pq.empty() && (int)out.size() < K) {
            Item it = pq.top();
            pq.pop();
            if (it.layer < 0) {
                KPath kp;
                kp.len = it.pre;
                vector<int> es;
                for (int d = it.dec; d >= 0; d = pool[d].parent) es.push_back(pool[d].edge);
                // order edges along the path from u
                vector<char> used(es.size(), 0);
                int x = q.u;
                kp.nodes.push_back(x);
                for (size_t c = 0; c < es.size(); c++) {
                    for (size_t t = 0; t < es.size(); t++) {
                        if (used[t]) continue;
                        int e = es[t];
                        if (g.eu[e] == x || g.ev[e] == x) {
                            used[t] = 1;
                            kp.edges.push_back(e);
                            x = g.eu[e] == x ? g.ev[e] : g.eu[e];
                            kp.nodes.push_back(x);
                            break;
                        }
                    }
                }
                out.push_back(move(kp));
                continue;
            }
            int i = it.layer, j = it.idx;
            int e = p.order[i], w = g.ew[e];
            if (sk[i][j] >= 0) {
                long long b = bestTo[i + 1][sk[i][j]];
                if (b > NEG) pq.push({it.pre + b, it.pre, i + 1, sk[i][j], it.dec, seq++});
            }
            if (tk[i][j] == COMPLETE) {
                pool.push_back({it.dec, e});
                pq.push({it.pre + w, it.pre + w, -1, 0, (int)pool.size() - 1, seq++});
            } else if (tk[i][j] >= 0) {
                long long b = bestTo[i + 1][tk[i][j]];
                if (b > NEG) {
                    pool.push_back({it.dec, e});
                    pq.push({it.pre + w + b, it.pre + w, i + 1, tk[i][j], (int)pool.size() - 1, seq++});
                }
            }
        }
        return total;
    }
};

// ---------------------------------------------------------------- main
template <class F>
static void parallelFor(size_t n, int threads, F f) {
    atomic<size_t> next(0);
    vector<thread> th;
    for (int t = 0; t < threads; t++)
        th.emplace_back([&, t]() {
            while (true) {
                size_t i = next.fetch_add(1);
                if (i >= n) break;
                f(t, i);
            }
        });
    for (auto &x : th) x.join();
}

int main(int argc, char **argv) {
    ENDMASK = 0;
    for (int s = 0; s < MAXSLOTS; s++) ENDMASK |= (u128)30 << (5 * s);
    if (argc < 3) {
        fprintf(stderr,
                "usage: solver bulk <graph> <queries> <out> [threads]\n"
                "       solver kbest <graph> <queries> <out.jsonl> <K> [threads]\n"
                "       solver info <graph>\n");
        return 1;
    }
    string mode = argv[1];
    Graph g = readGraph(argv[2]);
    Plan p = choosePlan(g);
    if (mode == "info") {
        printf("N %d M %d\nmax_frontier_width %d\nslots %d\n", g.n, g.m, p.maxw, p.nslots);
        printf("edge_order");
        for (int e : p.order) printf(" %d", e);
        printf("\nwidth_while_processing");
        for (int w : p.widthAt) printf(" %d", w);
        printf("\nfrontier_after_step");
        for (int L = 1; L <= p.M; L++) printf(" %d", (int)p.active[L].size());
        printf("\n");
        return 0;
    }
    if (mode == "bulk") {
        if (argc < 5) return 1;
        vector<Query> qs = readQueries(argv[3], g);
        int threads = argc > 5 ? atoi(argv[5]) : 8;
        if (threads < 1) threads = 1;
        vector<long long> ans(qs.size());
        vector<BulkWorker> ws;
        for (int t = 0; t < threads; t++) ws.emplace_back(g, p);
        parallelFor(qs.size(), threads, [&](int t, size_t i) { ans[i] = ws[t].solve(qs[i]); });
        FILE *f = fopen(argv[4], "w");
        if (!f) return 1;
        for (long long a : ans) fprintf(f, "%lld\n", a);
        fclose(f);
        return 0;
    }
    if (mode == "kbest") {
        if (argc < 6) return 1;
        vector<Query> qs = readQueries(argv[3], g);
        int K = atoi(argv[5]);
        int threads = argc > 6 ? atoi(argv[6]) : 8;
        if (threads < 1) threads = 1;
        vector<string> lines(qs.size());
        vector<KbestWorker> ws;
        for (int t = 0; t < threads; t++) ws.emplace_back(g, p);
        parallelFor(qs.size(), threads, [&](int t, size_t i) {
            const Query &q = qs[i];
            vector<KPath> paths;
            u128 cnt = ws[t].solve(q, K, paths);
            ostringstream os;
            os << "{\"u\":" << q.u << ",\"v\":" << q.v << ",\"f\":[" << q.f1 << "," << q.f2
               << "],\"count\":\"" << u128str(cnt) << "\",\"paths\":[";
            for (size_t j = 0; j < paths.size(); j++) {
                if (j) os << ",";
                os << "{\"len\":" << paths[j].len << ",\"edges\":[";
                for (size_t t2 = 0; t2 < paths[j].edges.size(); t2++)
                    os << (t2 ? "," : "") << paths[j].edges[t2];
                os << "],\"nodes\":[";
                for (size_t t2 = 0; t2 < paths[j].nodes.size(); t2++)
                    os << (t2 ? "," : "") << paths[j].nodes[t2];
                os << "]}";
            }
            os << "]}";
            lines[i] = os.str();
        });
        FILE *f = fopen(argv[4], "w");
        if (!f) return 1;
        for (auto &l : lines) fprintf(f, "%s\n", l.c_str());
        fclose(f);
        return 0;
    }
    fprintf(stderr, "unknown mode %s\n", mode.c_str());
    return 1;
}
