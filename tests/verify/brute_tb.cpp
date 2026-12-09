// Independent exhaustive check of the turn-back variant v2 (src/variant_turnback.py): NO frontier DP, NO variant
// graphs, NO big-M, no claim-set search over graphs.  Every simple path is enumerated by a plain DFS and scored
// directly against the rule table.
//
//   brute_tb pairs <graph.txt> <rules.txt> <queries.txt> <out.txt> <paths_out.txt> [threads] [emit_out.txt t0 .. t11]
//       per query "u v": all simple u-v paths.  out: "u v count longest" + per cfg " D n r1..rn"
//       (D = best ridden10 = len + best claim set, r* = the distinct route lengths among the D-maximising paths
//        (max 16)).  paths_out: "u v cfg ridden len s0 s1 ..." one D-maximising path per cfg (station ids).
//       emit: every path with len + best bonus(cfg) >= t_cfg for at least one cfg (t_cfg < 0: cfg not wanted) is
//       written to emit_out as "u v len s0 s1 ..." (for the enumeration check: a (path, claim set) with ridden >= T
//       exists iff the best claim set of the path reaches T).
//   brute_tb all <graph.txt> <rules.txt> <out.txt> [threads]
//       kept nodes K = stations of degree != 2 + all rule stations.  One unpruned DFS per source x: every DFS prefix
//       is a simple K-path x..y.  out: "C cid p q len nint s:off ..." (chain table) and
//       "T x y fcid lcid v0..v47" with v[mode*12+cfg] = max(len + bonus) over K-paths x..y whose first chain is fcid
//       and last chain is lcid; mode bit0 = x is a terminus of the route, bit1 = y is a terminus of the route
//       (a terminus-anchored instance only counts if its anchor station is a terminus; under 'ends' an excursion may
//       not contain a terminus; a terminus that is not a kept node is never a rule station).
//
// Scoring of one path (the verifier's reading, see tests/verify/tb_lib.py): an instance matches if its core is a
// contiguous run of the path in one direction with its anchors at path termini; its weight in a cfg is the largest
// bonus of an option that the cfg has (grade, ltd flag) and the overlap mode allows (forbid: no excursion station on
// the path; ends: no excursion station is a terminus; allow: always); the bonus of the path is the maximum total
// weight of matching instances no two of which share an excursion key.
//
// graph.txt: "N M" + M lines "u v w".   rules.txt (written by check_variant_turnback.py from the rule json):
//   NI, then per instance: "iid grade a0 a1 ncore c.. nkeys k.. nopt" + nopt lines "bonus ltdonly noff o.."
//   (ascending bonus; ltdonly = 1: the option exists only in the 'ltd' cfgs)
// cfg index = grade*6 + overlap*2 + ltd  (grade 0 a / 1 grey; overlap 0 forbid / 1 ends / 2 allow; ltd 0 noltd / 1 ltd)
// build: g++ -O3 -std=c++17 -pthread -o tests/verify/brute_tb tests/verify/brute_tb.cpp
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
using namespace std;
typedef unsigned __int128 M128;
static inline M128 bit(int i) { return (M128)1 << i; }
static const int NCFG = 12;

struct Opt { int bonus, ltdonly; vector<int> off; };
struct Inst { string iid; int grade, a0, a1; vector<int> core, keys; vector<Opt> opts; };
static int N, Mn;
static vector<vector<pair<int, int>>> SG;   // station graph: (to, w)
static vector<Inst> INST;

static void die(const char *m) { fprintf(stderr, "brute_tb: %s\n", m); exit(2); }

struct CEdge { int to, w, direct, cid, slot; };
struct Chain { int p, q, len; vector<int> st, off; };   // p, q = kept ids; st/off = interior stations and offsets from p
static const int MAXC = 8, MAXO = 8, MAXMATCH = 48;
struct KI {
    int grade, a0, a1, n, nopt; int core[MAXC]; int bonus[MAXO]; unsigned char ltdonly[MAXO]; M128 off[MAXO]; M128 req;
    uint64_t keymask; int wa[2]; M128 offmax; bool anyLtdOnly;
};
struct CG {
    int n = 0;
    vector<int> orig, id;
    vector<vector<CEdge>> adj;
    vector<M128> nb;
    vector<Chain> chains;
    vector<KI> ki;
    vector<vector<int>> byNode;
    void build(const vector<char> &kept, int u, int v) {   // u, v: route termini (or -1): anchors are pre-filtered
        id.assign(N, -1);
        for (int i = 0; i < N; i++) if (kept[i]) { id[i] = n++; orig.push_back(i); }
        if (n > 127) die("too many kept nodes");
        adj.assign(n, {}); nb.assign(n, 0);
        for (int a = 0; a < n; a++) {
            int i = orig[a];
            for (auto &e0 : SG[i]) {
                Chain c; c.p = a; c.len = e0.second;
                int prev = i, cur = e0.first;
                while (id[cur] < 0) {
                    if (SG[cur].size() != 2) die("unkept station of degree != 2");
                    c.st.push_back(cur); c.off.push_back(c.len);
                    auto &x = SG[cur][0], &y = SG[cur][1];
                    auto &nx = (x.first != prev) ? x : y;
                    if (x.first == y.first) die("double edge at a degree-2 station");
                    prev = cur; c.len += nx.second; cur = nx.first;
                }
                c.q = id[cur];
                if (c.q == a) die("loop chain");
                if (c.q < a) continue;                     // created from its smaller end
                int cid = chains.size();
                int sa = adj[a].size(), sb = adj[c.q].size();
                adj[a].push_back({ c.q, c.len, c.st.empty() ? 1 : 0, cid, sb });
                adj[c.q].push_back({ a, c.len, c.st.empty() ? 1 : 0, cid, sa });
                nb[a] |= bit(c.q); nb[c.q] |= bit(a);
                chains.push_back(c);
            }
        }
        size_t ne = 0; for (auto &a : adj) ne += a.size();
        if (ne != 2 * chains.size()) die("chain bookkeeping");
        byNode.assign(n, {});
        for (auto &I : INST) {
            if (u >= 0) {                                   // pairs mode: drop instances that cannot match these termini
                if (I.a0 && I.core[0] != u && I.core[0] != v) continue;
                if (I.a1 && I.core.back() != u && I.core.back() != v) continue;
            }
            KI k; k.grade = I.grade; k.a0 = I.a0; k.a1 = I.a1; k.n = I.core.size(); k.nopt = I.opts.size();
            if (k.n > MAXC || k.nopt > MAXO || k.n < 2 || k.nopt < 1) die("instance too large");
            k.req = 0; k.keymask = 0; k.wa[0] = k.wa[1] = 0; k.offmax = 0; k.anyLtdOnly = false;
            for (int key : I.keys) { if (key < 0 || key > 63) die("key id"); k.keymask |= (uint64_t)1 << key; }
            if (!k.keymask) die("instance without an excursion key");
            for (int t = 0; t < k.n; t++) { if (id[I.core[t]] < 0) die("core station not kept"); k.core[t] = id[I.core[t]]; k.req |= bit(k.core[t]); }
            for (int o = 0; o < k.nopt; o++) {
                k.bonus[o] = I.opts[o].bonus; k.off[o] = 0; k.ltdonly[o] = I.opts[o].ltdonly;
                if (o && k.bonus[o] < k.bonus[o - 1]) die("options not ascending");
                for (int s : I.opts[o].off) { if (id[s] < 0) die("off station not kept"); k.off[o] |= bit(id[s]); }
                if (k.off[o] & k.req) die("excursion station on the pattern");
                k.wa[1] = max(k.wa[1], k.bonus[o]);
                if (!k.ltdonly[o]) k.wa[0] = max(k.wa[0], k.bonus[o]); else k.anyLtdOnly = true;
                k.offmax |= k.off[o];
            }
            for (int t = 0; t < k.n; t++) byNode[k.core[t]].push_back(ki.size());
            ki.push_back(k);
        }
    }
};

struct Match { const KI *k; bool nx, ny; };

// does instance I match the path?  pos[kept id] = index on the path or -1; direct[i] = the hop i-1 -> i is one segment;
// L = number of kept nodes on the path.  nx / ny = it needs index 0 / index L-1 to be a route terminus.
static inline bool matchAt(const KI &I, const int *pos, const unsigned char *direct, int L, bool &nx, bool &ny) {
    int p = pos[I.core[0]], d = pos[I.core[1]] - p;
    if (d != 1 && d != -1) return false;
    for (int t = 1; t < I.n; t++) {
        int a = p + (t - 1) * d, b = p + t * d;
        if (pos[I.core[t]] != b || !direct[a > b ? a : b]) return false;
    }
    int e = p + (I.n - 1) * d;
    nx = ny = false;
    if (I.a0) { if (d == 1) { if (p != 0) return false; nx = true; } else { if (p != L - 1) return false; ny = true; } }
    if (I.a1) { if (d == 1) { if (e != L - 1) return false; ny = true; } else { if (e != 0) return false; nx = true; } }
    return true;
}

static int mwis(uint32_t cand, const int *w, const uint32_t *conf) {
    if (!cand) return 0;
    int i = __builtin_ctz(cand); uint32_t rest = cand & (cand - 1);
    if (!(conf[i] & rest)) return w[i] + mwis(rest, w, conf);
    return max(w[i] + mwis(rest & ~conf[i], w, conf), mwis(rest, w, conf));
}

// v[mode*12 + cfg] = best total bonus for modes mlo..mhi (mode bit0: index 0 is a terminus (station bit xb),
// bit1: index L-1 is a terminus (station bit yb)); vis = kept nodes on the path
static inline void score(const Match *m, int k, M128 vis, M128 xb, M128 yb, int mlo, int mhi, int *v) {
    for (int i = mlo * NCFG; i < (mhi + 1) * NCFG; i++) v[i] = 0;
    if (k > 30) die("too many matches");
    int wf[MAXMATCH][2], we[MAXMATCH][4][2];
    uint64_t seen = 0; bool conflict = false;
    for (int i = 0; i < k; i++) {
        const KI &I = *m[i].k;
        if (seen & I.keymask) conflict = true;
        seen |= I.keymask;
        // shortcuts (same result as the scans below): nothing of the largest excursion is in the way -> the largest
        // option of each ltd class; without 'ltd only' options both ltd classes have the same weight
        bool fAll = (I.offmax & vis) == 0, eAll = (I.offmax & (xb | yb)) == 0;
        for (int l = 1; l >= 0; l--) {
            if (l == 0 && !I.anyLtdOnly) {
                wf[i][0] = wf[i][1];
                for (int mode = mlo; mode <= mhi; mode++) we[i][mode][0] = we[i][mode][1];
                break;
            }
            if (fAll) wf[i][l] = I.wa[l];
            else {
                wf[i][l] = 0;
                for (int o = I.nopt - 1; o >= 0; o--) if ((I.off[o] & vis) == 0 && (l || !I.ltdonly[o])) { wf[i][l] = I.bonus[o]; break; }
            }
            for (int mode = mlo; mode <= mhi; mode++) {
                if (eAll) { we[i][mode][l] = I.wa[l]; continue; }
                M128 T = ((mode & 1) ? xb : (M128)0) | ((mode & 2) ? yb : (M128)0);
                we[i][mode][l] = 0;
                for (int o = I.nopt - 1; o >= 0; o--) if ((I.off[o] & T) == 0 && (l || !I.ltdonly[o])) { we[i][mode][l] = I.bonus[o]; break; }
            }
        }
    }
    if (!conflict) {
        for (int i = 0; i < k; i++) {
            const KI &I = *m[i].k;
            for (int mode = mlo; mode <= mhi; mode++) {
                if ((m[i].nx && !(mode & 1)) || (m[i].ny && !(mode & 2))) continue;
                for (int g = I.grade; g < 2; g++) {
                    int *vm = v + mode * NCFG + g * 6;
                    vm[0] += wf[i][0]; vm[1] += wf[i][1]; vm[2] += we[i][mode][0]; vm[3] += we[i][mode][1]; vm[4] += I.wa[0]; vm[5] += I.wa[1];
                }
            }
        }
        return;
    }
    uint32_t conf[MAXMATCH];
    for (int i = 0; i < k; i++) { conf[i] = 0; for (int j = 0; j < k; j++) if (j != i && (m[i].k->keymask & m[j].k->keymask)) conf[i] |= 1u << j; }
    for (int mode = mlo; mode <= mhi; mode++)
        for (int c = 0; c < NCFG; c++) {
            int g = c / 6, ov = (c % 6) / 2, l = c % 2;
            int w[MAXMATCH]; uint32_t cand = 0;
            for (int i = 0; i < k; i++) {
                const KI &I = *m[i].k;
                w[i] = 0;
                if ((m[i].nx && !(mode & 1)) || (m[i].ny && !(mode & 2))) continue;
                if (I.grade > g) continue;
                w[i] = ov == 0 ? wf[i][l] : ov == 1 ? we[i][mode][l] : I.wa[l];
                if (w[i] > 0) cand |= 1u << i;
            }
            v[mode * NCFG + c] = mwis(cand, w, conf);
        }
}

// ------------------------------------------------------------------------------------------------ pairs mode
static long long EMIT_T[NCFG]; static FILE *EMIT_F = nullptr; static mutex EMIT_MX; static atomic<unsigned long long> EMITTED(0);
struct PairRes {
    unsigned long long cnt = 0; long long longest = -1;
    int best[NCFG], plen[NCFG];
    vector<int> r10[NCFG], path[NCFG];
    PairRes() { for (int c = 0; c < NCFG; c++) { best[c] = -1; plen[c] = 0; } }
};
struct PairCtx {
    CG g; int src, tgt, U, V; PairRes R;
    int pos[128]; unsigned char direct[128]; int nodeAt[128], cidAt[128];
    bool reach(int from, M128 vis) {
        M128 seen = bit(from), fr = seen, T = bit(tgt);
        while (fr) {
            M128 nx = 0;
            while (fr) {
                uint64_t lo = (uint64_t)fr; int i = lo ? __builtin_ctzll(lo) : 64 + __builtin_ctzll((uint64_t)(fr >> 64));
                fr &= fr - 1; nx |= g.nb[i];
            }
            nx &= ~vis; nx &= ~seen;
            if (nx & T) return true;
            seen |= nx; fr = nx;
        }
        return false;
    }
    void stations(int depth, vector<int> &out) {
        out.clear(); out.push_back(g.orig[nodeAt[0]]);
        for (int d = 1; d <= depth; d++) {
            const Chain &c = g.chains[cidAt[d]];
            if (c.p == nodeAt[d - 1]) out.insert(out.end(), c.st.begin(), c.st.end());
            else out.insert(out.end(), c.st.rbegin(), c.st.rend());
            out.push_back(g.orig[nodeAt[d]]);
        }
    }
    void leaf(int depth, M128 vis, int len) {
        R.cnt++; if (len > R.longest) R.longest = len;
        Match m[MAXMATCH]; int k = 0;
        for (const KI &I : g.ki) {                          // from scratch at every leaf (the 'all' mode matches incrementally)
            if ((vis & I.req) != I.req) continue;
            bool nx, ny;
            if (!matchAt(I, pos, direct, depth + 1, nx, ny)) continue;
            if (k >= MAXMATCH) die("MAXMATCH");
            m[k++] = { &I, nx, ny };
        }
        int v[4 * NCFG];
        score(m, k, vis, bit(src), bit(tgt), 3, 3, v);
        const int *b = v + 3 * NCFG;
        for (int c = 0; c < NCFG; c++) {
            int val = len + b[c];
            if (val > R.best[c]) { R.best[c] = val; R.plen[c] = len; R.r10[c].clear(); R.r10[c].push_back(len); stations(depth, R.path[c]); }
            else if (val == R.best[c] && R.r10[c].size() < 16 && find(R.r10[c].begin(), R.r10[c].end(), len) == R.r10[c].end()) R.r10[c].push_back(len);
        }
        bool em = false;
        if (EMIT_F) for (int c = 0; c < NCFG; c++) if (EMIT_T[c] >= 0 && len + b[c] >= EMIT_T[c]) em = true;
        if (em) {
            vector<int> st; stations(depth, st);
            string s = to_string(U) + " " + to_string(V) + " " + to_string(len);
            for (int x : st) { s += ' '; s += to_string(x); }
            s += '\n';
            lock_guard<mutex> lk(EMIT_MX);
            fputs(s.c_str(), EMIT_F); EMITTED++;
        }
    }
    void dfs(int x, M128 vis, int len, int depth) {
        if (x == tgt) { leaf(depth, vis, len); return; }
        for (const CEdge &e : g.adj[x]) {
            if ((vis >> e.to) & 1) continue;
            M128 v2 = vis | bit(e.to);
            if (e.to != tgt && !reach(e.to, v2)) continue;
            pos[e.to] = depth + 1; direct[depth + 1] = e.direct; nodeAt[depth + 1] = e.to; cidAt[depth + 1] = e.cid;
            dfs(e.to, v2, len + e.w, depth + 1);
            pos[e.to] = -1;
        }
    }
};

static vector<char> baseKept() {
    vector<char> kept(N, 0);
    for (int i = 0; i < N; i++) if (SG[i].size() != 2) kept[i] = 1;
    for (auto &I : INST) {
        for (int s : I.core) kept[s] = 1;
        for (auto &o : I.opts) for (int s : o.off) kept[s] = 1;
    }
    return kept;
}

static PairRes solvePair(int u, int v) {
    PairCtx *c = new PairCtx();
    vector<char> kept = baseKept(); kept[u] = kept[v] = 1;
    c->g.build(kept, u, v);
    for (int i = 0; i < 128; i++) c->pos[i] = -1;
    int s = c->g.id[u]; c->tgt = c->g.id[v]; c->src = s; c->U = u; c->V = v;
    c->pos[s] = 0; c->nodeAt[0] = s; c->direct[0] = 0;
    if (c->reach(s, bit(s))) c->dfs(s, bit(s), 0, 0);
    PairRes r = c->R; delete c; return r;
}

// ------------------------------------------------------------------------------------------------ all mode
static const int MAXD = 8, NV = 4 * NCFG;
struct AllWork {
    const CG *g; int first; vector<int> T; unsigned long long visits = 0, matched = 0;
    int pos[128]; unsigned char direct[128];
    Match pers[64]; int np = 0; M128 xb;
    inline int *at(int y, int f, int l) { return &T[(((size_t)y * MAXD + f) * MAXD + l) * NV]; }
    void dfs(int x, M128 vis, int len, int depth, int lastslot) {
        visits++;
        int np0 = np;
        Match all[MAXMATCH]; int nt = 0;
        // an instance starts to match exactly when its last core node is appended to the path
        for (int kix : g->byNode[x]) {
            const KI &I = g->ki[kix];
            if ((vis & I.req) != I.req) continue;
            bool nx, ny;
            if (!matchAt(I, pos, direct, depth + 1, nx, ny)) continue;
            if (ny) { if (nt >= 16) die("transient matches"); all[nt++] = { &I, nx, ny }; }   // only while x is the last node
            else { if (np >= 30) die("persistent matches"); pers[np++] = { &I, nx, false }; }
        }
        int *cell = at(x, first, lastslot);
        if (np + nt == 0) { for (int i = 0; i < NV; i++) if (len > cell[i]) cell[i] = len; }
        else {
            matched++;
            for (int i = 0; i < np; i++) all[nt + i] = pers[i];
            int v[NV];
            score(all, nt + np, vis, xb, bit(x), 0, 3, v);
            for (int i = 0; i < NV; i++) { int val = len + v[i]; if (val > cell[i]) cell[i] = val; }
        }
        for (const CEdge &e : g->adj[x]) {
            if ((vis >> e.to) & 1) continue;
            pos[e.to] = depth + 1; direct[depth + 1] = e.direct;
            dfs(e.to, vis | bit(e.to), len + e.w, depth + 1, e.slot);
            pos[e.to] = -1;
        }
        np = np0;
    }
};

int main(int argc, char **argv) {
    if (argc < 5) die("usage");
    string mode = argv[1];
    FILE *f = fopen(argv[2], "r"); if (!f) die("graph");
    if (fscanf(f, "%d %d", &N, &Mn) != 2) die("graph header");
    SG.assign(N, {});
    for (int i = 0; i < Mn; i++) { int a, b, w; if (fscanf(f, "%d %d %d", &a, &b, &w) != 3) die("graph edge"); if (a == b || w <= 0) die("bad edge"); SG[a].push_back({ b, w }); SG[b].push_back({ a, w }); }
    fclose(f);
    f = fopen(argv[3], "r"); if (!f) die("rules");
    int NI; if (fscanf(f, "%d", &NI) != 1) die("rules header");
    for (int i = 0; i < NI; i++) {
        char buf[256]; Inst I; int nc, nk, no;
        if (fscanf(f, "%255s %d %d %d %d", buf, &I.grade, &I.a0, &I.a1, &nc) != 5) die("rules instance");
        I.iid = buf; I.core.resize(nc);
        for (int t = 0; t < nc; t++) if (fscanf(f, "%d", &I.core[t]) != 1) die("rules core");
        if (fscanf(f, "%d", &nk) != 1) die("rules nkeys");
        I.keys.resize(nk);
        for (int t = 0; t < nk; t++) if (fscanf(f, "%d", &I.keys[t]) != 1) die("rules keys");
        if (fscanf(f, "%d", &no) != 1) die("rules nopt");
        I.opts.resize(no);
        for (int o = 0; o < no; o++) {
            int nf; if (fscanf(f, "%d %d %d", &I.opts[o].bonus, &I.opts[o].ltdonly, &nf) != 3) die("rules opt");
            I.opts[o].off.resize(nf);
            for (int t = 0; t < nf; t++) if (fscanf(f, "%d", &I.opts[o].off[t]) != 1) die("rules off");
        }
        INST.push_back(I);
    }
    fclose(f);
    if (mode == "pairs") {
        if (argc < 7) die("usage pairs");
        vector<pair<int, int>> Q;
        f = fopen(argv[4], "r"); if (!f) die("queries");
        { int a, b; while (fscanf(f, "%d %d", &a, &b) == 2) Q.push_back({ a, b }); }
        fclose(f);
        int Tn = argc > 7 ? atoi(argv[7]) : 8;
        if (argc > 8) {
            if (argc != 9 + NCFG) die("emit: need one threshold per cfg");
            EMIT_F = fopen(argv[8], "w"); if (!EMIT_F) die("emit file");
            for (int c = 0; c < NCFG; c++) EMIT_T[c] = atoll(argv[9 + c]);
        }
        vector<PairRes> R(Q.size());
        atomic<size_t> next(0); vector<thread> th;
        for (int t = 0; t < Tn; t++) th.emplace_back([&]() { for (;;) { size_t i = next++; if (i >= Q.size()) break; R[i] = solvePair(Q[i].first, Q[i].second); } });
        for (auto &t : th) t.join();
        if (EMIT_F) fclose(EMIT_F);
        f = fopen(argv[5], "w"); FILE *fp = fopen(argv[6], "w"); if (!f || !fp) die("out");
        for (size_t i = 0; i < Q.size(); i++) {
            fprintf(f, "%d %d %llu %lld", Q[i].first, Q[i].second, R[i].cnt, R[i].longest);
            for (int c = 0; c < NCFG; c++) {
                fprintf(f, " %d %zu", R[i].best[c], R[i].r10[c].size());
                for (int x : R[i].r10[c]) fprintf(f, " %d", x);
                fprintf(fp, "%d %d %d %d %d", Q[i].first, Q[i].second, c, R[i].best[c], R[i].plen[c]);
                for (int s : R[i].path[c]) fprintf(fp, " %d", s);
                fprintf(fp, "\n");
            }
            fprintf(f, "\n");
        }
        fclose(f); fclose(fp);
        fprintf(stderr, "emitted %llu paths\n", (unsigned long long)EMITTED);
        return 0;
    }
    if (mode == "all") {
        CG g; g.build(baseKept(), -1, -1);
        for (auto &a : g.adj) if ((int)a.size() > MAXD) die("degree too large");
        int Tn = argc > 5 ? atoi(argv[5]) : 8;
        vector<AllWork> W(g.n);
        // largest sources first is not needed: sources are taken in order by an atomic counter
        atomic<int> next(0), done(0); vector<thread> th;
        for (int t = 0; t < Tn; t++) th.emplace_back([&]() {
            for (;;) {
                int u = next++; if (u >= g.n) break;
                AllWork &w = W[u]; w.g = &g; w.T.assign((size_t)g.n * MAXD * MAXD * NV, -1);
                for (int i = 0; i < 128; i++) w.pos[i] = -1;
                w.pos[u] = 0; w.direct[0] = 0; w.xb = bit(u); w.np = 0;
                for (size_t k = 0; k < g.adj[u].size(); k++) {
                    const CEdge &e = g.adj[u][k];
                    w.first = (int)k; w.pos[e.to] = 1; w.direct[1] = e.direct;
                    w.dfs(e.to, bit(u) | bit(e.to), e.w, 1, e.slot);
                    w.pos[e.to] = -1;
                }
                int d = ++done;
                fprintf(stderr, "source %d/%d done\n", d, g.n);
            }
        });
        for (auto &t : th) t.join();
        f = fopen(argv[4], "w"); if (!f) die("out");
        for (size_t c = 0; c < g.chains.size(); c++) {
            const Chain &ch = g.chains[c];
            fprintf(f, "C %zu %d %d %d %zu", c, g.orig[ch.p], g.orig[ch.q], ch.len, ch.st.size());
            for (size_t i = 0; i < ch.st.size(); i++) fprintf(f, " %d:%d", ch.st[i], ch.off[i]);
            fprintf(f, "\n");
        }
        unsigned long long vis = 0, mat = 0;
        for (int u = 0; u < g.n; u++) {
            vis += W[u].visits; mat += W[u].matched;
            for (int v = 0; v < g.n; v++) if (v != u)
                for (size_t a = 0; a < g.adj[u].size(); a++) for (size_t b = 0; b < g.adj[v].size(); b++) {
                    int *cell = W[u].at(v, (int)a, (int)b);
                    if (cell[0] < 0) continue;
                    fprintf(f, "T %d %d %d %d", g.orig[u], g.orig[v], g.adj[u][a].cid, g.adj[v][b].cid);
                    for (int i = 0; i < NV; i++) fprintf(f, " %d", cell[i]);
                    fprintf(f, "\n");
                }
        }
        fclose(f);
        fprintf(stderr, "kept nodes %d, chains %zu, instances %zu; simple K-paths enumerated %llu (with >=1 matching instance: %llu)\n", g.n, g.chains.size(), g.ki.size(), vis, mat);
        return 0;
    }
    die("unknown mode");
    return 1;
}
