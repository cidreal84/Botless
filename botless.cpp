// Botless in C++. Build: c++ -O3 -std=c++17 -pthread botless.cpp -o botless_cpp
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>
using U64 = uint64_t;

enum { PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING, NONE = 6 };
constexpr int MATE = 32000, INF = 32500, MAXPLY = 100;

static int lsb(U64 b) { return __builtin_ctzll(b); }
static int msb(U64 b) { return 63 - __builtin_clzll(b); }
static int popc(U64 b) { return __builtin_popcountll(b); }
static int pop(U64 &b) { int s = lsb(b); b &= b - 1; return s; }

static U64 KNIGHT_A[64], KING_A[64], PAWN_A[2][64], RAY[8][64], ZP[2][6][64], ZC[16], ZE[8], ZS;
static U64 PASSED[2][64], FILEBB[8], ADJ[8];
static const int DR[8] = {1, 1, 0, -1, -1, -1, 0, 1}, DF[8] = {0, 1, 1, 1, 0, -1, -1, -1};

static U64 ray(int d, int s, U64 occ) {
    U64 a = RAY[d][s], blockers = a & occ;
    if (blockers) {
        bool up = d == 0 || d == 1 || d == 2 || d == 7;
        a ^= RAY[d][up ? lsb(blockers) : msb(blockers)];
    }
    return a;
}
static U64 bishopA(int s, U64 o) { return ray(1, s, o) | ray(3, s, o) | ray(5, s, o) | ray(7, s, o); }
static U64 rookA(int s, U64 o) { return ray(0, s, o) | ray(2, s, o) | ray(4, s, o) | ray(6, s, o); }

static U64 rnd() {
    static U64 x = 0x9E3779B97F4A7C15ULL;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    return x;
}

static void init() {
    for (int s = 0; s < 64; s++) {
        int r = s / 8, f = s % 8;
        auto add = [&](U64 &bb, int dr, int df) {
            int y = r + dr, x = f + df;
            if (y >= 0 && y < 8 && x >= 0 && x < 8) bb |= 1ULL << (y * 8 + x);
        };
        for (auto &d : {std::pair<int,int>{2,1},{1,2},{-1,2},{-2,1},{-2,-1},{-1,-2},{1,-2},{2,-1}})
            add(KNIGHT_A[s], d.first, d.second);
        for (int d = 0; d < 8; d++) {
            add(KING_A[s], DR[d], DF[d]);
            for (int k = 1; k < 8; k++) add(RAY[d][s], DR[d] * k, DF[d] * k);
        }
        add(PAWN_A[0][s], 1, -1); add(PAWN_A[0][s], 1, 1);
        add(PAWN_A[1][s], -1, -1); add(PAWN_A[1][s], -1, 1);
        for (int c = 0; c < 2; c++)
            for (int y = 0; y < 8; y++)
                if (c == 0 ? y > r : y < r)
                    for (int x = std::max(0, f - 1); x <= std::min(7, f + 1); x++)
                        PASSED[c][s] |= 1ULL << (y * 8 + x);
    }
    for (int f = 0; f < 8; f++) FILEBB[f] = 0x0101010101010101ULL << f;
    for (int f = 0; f < 8; f++) ADJ[f] = (f ? FILEBB[f - 1] : 0) | (f < 7 ? FILEBB[f + 1] : 0);
    for (auto &a : ZP) for (auto &b : a) for (auto &z : b) z = rnd();
    for (auto &z : ZC) z = rnd();
    for (auto &z : ZE) z = rnd();
    ZS = rnd();
}

struct Move {
    uint8_t from = 0, to = 0, promo = NONE;
    bool operator==(const Move &o) const { return from == o.from && to == o.to && promo == o.promo; }
    bool ok() const { return from != to; }
    std::string uci() const {
        if (!ok()) return "0000";
        std::string s = {char('a' + from % 8), char('1' + from / 8), char('a' + to % 8), char('1' + to / 8)};
        if (promo != NONE) s += "pnbrqk"[promo];
        return s;
    }
};

struct List {
    Move m[256]; int n = 0;
    void add(int f, int t, int p = NONE) { m[n++] = {uint8_t(f), uint8_t(t), uint8_t(p)}; }
};

struct Board {
    U64 bb[2][6] = {}, occ[2] = {}, key = 0;
    int8_t sq[64];
    int side = 0, castle = 0, ep = -1, half = 0;

    void put(int c, int p, int s) { bb[c][p] |= 1ULL << s; occ[c] |= 1ULL << s; sq[s] = c * 8 + p; key ^= ZP[c][p][s]; }
    void take(int s) {
        int c = sq[s] / 8, p = sq[s] % 8;
        bb[c][p] &= ~(1ULL << s); occ[c] &= ~(1ULL << s); sq[s] = -1; key ^= ZP[c][p][s];
    }
    U64 all() const { return occ[0] | occ[1]; }
    bool attacked(int s, int by) const {
        U64 o = all();
        return (PAWN_A[by ^ 1][s] & bb[by][PAWN]) || (KNIGHT_A[s] & bb[by][KNIGHT]) || (KING_A[s] & bb[by][KING])
            || (bishopA(s, o) & (bb[by][BISHOP] | bb[by][QUEEN])) || (rookA(s, o) & (bb[by][ROOK] | bb[by][QUEEN]));
    }
    bool inCheck() const { return attacked(lsb(bb[side][KING]), side ^ 1); }

    void set(const std::string &fen) {
        *this = Board();
        std::memset(sq, -1, sizeof sq);
        std::istringstream in(fen);
        std::string pl, stm, cs, eps;
        in >> pl >> stm >> cs >> eps >> half;
        int s = 56;
        for (char ch : pl) {
            if (ch == '/') s -= 16;
            else if (isdigit(ch)) s += ch - '0';
            else {
                size_t idx = std::string("pnbrqk").find(tolower(ch));
                if (idx == std::string::npos || s < 0 || s >= 64) continue;
                put(isupper(ch) ? 0 : 1, int(idx), s++);
            }
        }
        side = stm == "b";
        if (side) key ^= ZS;
        for (char ch : cs) { size_t i = std::string("KQkq").find(ch); if (i != std::string::npos) castle |= 1 << i; }
        key ^= ZC[castle];
        if (eps.size() == 2 && eps[0] >= 'a' && eps[0] <= 'h' && eps[1] >= '1' && eps[1] <= '8') {
            int e = (eps[1] - '1') * 8 + eps[0] - 'a';
            if (PAWN_A[side ^ 1][e] & bb[side][PAWN]) { ep = e; key ^= ZE[e % 8]; }
        }
    }

    // returns false if the move leaves the mover in check
    bool make(const Move &m) {
        int us = side, them = us ^ 1, p = sq[m.from] % 8;
        half++;
        if (sq[m.to] >= 0) { take(m.to); half = 0; }
        if (p == PAWN) {
            half = 0;
            if (m.to == ep) take(us ? m.to + 8 : m.to - 8);
        }
        take(m.from);
        put(us, m.promo != NONE ? m.promo : p, m.to);
        if (p == KING && std::abs(m.to - m.from) == 2) {
            int rf = m.to > m.from ? m.from + 3 : m.from - 4, rt = (m.from + m.to) / 2;
            take(rf); put(us, ROOK, rt);
        }
        if (ep >= 0) key ^= ZE[ep % 8];
        ep = -1;
        if (p == PAWN && std::abs(m.to - m.from) == 16) {
            int e = (m.from + m.to) / 2;
            if (PAWN_A[us][e] & bb[them][PAWN]) { ep = e; key ^= ZE[e % 8]; }
        }
        key ^= ZC[castle];
        for (int s : {int(m.from), int(m.to)}) {
            if (s == 4) castle &= ~3; if (s == 7) castle &= ~1; if (s == 0) castle &= ~2;
            if (s == 60) castle &= ~12; if (s == 63) castle &= ~4; if (s == 56) castle &= ~8;
        }
        key ^= ZC[castle] ^ ZS;
        side = them;
        return !attacked(lsb(bb[us][KING]), them);
    }
    void makeNull() { if (ep >= 0) key ^= ZE[ep % 8]; ep = -1; side ^= 1; key ^= ZS; half = 0; }

    void gen(List &l, bool noisy) const {
        int us = side, them = us ^ 1, up = us ? -8 : 8;
        U64 o = all(), targets = noisy ? occ[them] : ~occ[us];
        U64 pawns = bb[us][PAWN];
        while (pawns) {
            int s = pop(pawns), t = s + up;
            bool last = us ? t < 8 : t >= 56;
            auto push = [&](int to) {
                if (!last) l.add(s, to);
                else for (int p : {QUEEN, ROOK, BISHOP, KNIGHT}) { l.add(s, to, p); if (noisy) break; }
            };
            U64 caps = PAWN_A[us][s] & (occ[them] | (ep >= 0 ? 1ULL << ep : 0));
            while (caps) push(pop(caps));
            if (!(o >> t & 1) && (!noisy || last)) {
                push(t);
                if (!noisy && (us ? s / 8 == 6 : s / 8 == 1) && !(o >> (t + up) & 1)) l.add(s, t + up);
            }
        }
        for (int p = KNIGHT; p <= KING; p++) {
            U64 b = bb[us][p];
            while (b) {
                int s = pop(b);
                U64 a = p == KNIGHT ? KNIGHT_A[s] : p == BISHOP ? bishopA(s, o) : p == ROOK ? rookA(s, o)
                        : p == QUEEN ? bishopA(s, o) | rookA(s, o) : KING_A[s];
                a &= targets;
                while (a) l.add(s, pop(a));
            }
        }
        if (noisy) return;
        int k = us ? 60 : 4, bits = us ? castle >> 2 : castle;
        if ((bits & 3) && sq[k] == us * 8 + KING && !attacked(k, them)) {
            if ((bits & 1) && sq[k + 3] == us * 8 + ROOK && !(o & (3ULL << (k + 1)))
                && !attacked(k + 1, them) && !attacked(k + 2, them)) l.add(k, k + 2);
            if ((bits & 2) && sq[k - 4] == us * 8 + ROOK && !(o & (7ULL << (k - 3)))
                && !attacked(k - 1, them) && !attacked(k - 2, them)) l.add(k, k - 2);
        }
    }
};

static U64 perft(const Board &b, int d) {
    List l; b.gen(l, false);
    U64 n = 0;
    for (int i = 0; i < l.n; i++) {
        Board c = b;
        if (c.make(l.m[i])) n += d == 1 ? 1 : perft(c, d - 1);
    }
    return n;
}

// ---------- evaluation (tables written with rank 8 on top) ----------
static const int VAL_MG[6] = {90, 320, 335, 480, 950, 0}, VAL_EG[6] = {115, 300, 320, 530, 950, 0};
static const int PST[5][64] = {
 {0,0,0,0,0,0,0,0, 50,50,50,50,50,50,50,50, 10,10,20,30,30,20,10,10, 5,5,10,25,25,10,5,5,
  0,0,0,20,20,0,0,0, 5,-5,-10,0,0,-10,-5,5, 5,10,10,-20,-20,10,10,5, 0,0,0,0,0,0,0,0},
 {-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,0,0,0,0,-20,-40, -30,0,10,15,15,10,0,-30, -30,5,15,20,20,15,5,-30,
  -30,0,15,20,20,15,0,-30, -30,5,10,15,15,10,5,-30, -40,-20,0,5,5,0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50},
 {-20,-10,-10,-10,-10,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,10,10,5,0,-10, -10,5,5,10,10,5,5,-10,
  -10,0,10,10,10,10,0,-10, -10,10,10,10,10,10,10,-10, -10,5,0,0,0,0,5,-10, -20,-10,-10,-10,-10,-10,-10,-20},
 {0,0,0,0,0,0,0,0, 5,10,10,10,10,10,10,5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5,
  -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, 0,0,0,5,5,0,0,0},
 {-20,-10,-10,-5,-5,-10,-10,-20, -10,0,0,0,0,0,0,-10, -10,0,5,5,5,5,0,-10, -5,0,5,5,5,5,0,-5,
  0,0,5,5,5,5,0,-5, -10,5,5,5,5,5,0,-10, -10,0,5,0,0,0,0,-10, -20,-10,-10,-5,-5,-10,-10,-20}};
static const int KMG[64] = {-30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30,
 -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30, -20,-30,-30,-40,-40,-30,-30,-20,
 -10,-20,-20,-20,-20,-20,-20,-10, 20,20,0,0,0,0,20,20, 20,30,10,0,0,10,30,20};
static const int KEG[64] = {-50,-40,-30,-20,-20,-30,-40,-50, -30,-20,-10,0,0,-10,-20,-30, -30,-10,20,30,30,20,-10,-30,
 -30,-10,30,40,40,30,-10,-30, -30,-10,30,40,40,30,-10,-30, -30,-10,20,30,30,20,-10,-30, -30,-30,0,0,0,0,-30,-30,
 -50,-30,-30,-30,-30,-30,-30,-50};

// How much danger side c's pieces put the other king in (middlegame centipawns).
// all[x] = every square side x attacks, noKing[x] = the same without its king.
static int kingDanger(const Board &b, int c, const U64 *att, const U64 *all, const U64 *noKing) {
    static const int W[6] = {0, 2, 2, 3, 4, 0};
    int them = c ^ 1, ek = lsb(b.bb[them][KING]);
    U64 o = b.all(), ring = KING_A[ek] | (1ULL << ek);
    U64 zone = ring | (them ? KING_A[ek] >> 8 : KING_A[ek] << 8);
    int attackers = 0, units = 0;
    for (int p = KNIGHT; p <= QUEEN; p++) {
        U64 bits = b.bb[c][p];
        while (bits) {
            int s = pop(bits);
            if (att[s] & zone) { attackers++; units += W[p] + popc(att[s] & ring); }
        }
    }
    bool queen = b.bb[c][QUEEN];
    if (!attackers || (attackers < 2 && !queen)) return 0;
    // squares by the king that only the king itself defends
    units += 2 * popc(KING_A[ek] & all[c] & ~noKing[them]);
    // checks we could give next move without losing the checking piece
    U64 safe = ~b.occ[c] & (~all[them] | (all[c] & ~noKing[them] & KING_A[ek]));
    U64 diag = bishopA(ek, o), line = rookA(ek, o), by[6] = {0};
    for (int p = KNIGHT; p <= QUEEN; p++) {
        U64 bits = b.bb[c][p];
        while (bits) by[p] |= att[pop(bits)];
    }
    if (by[KNIGHT] & KNIGHT_A[ek] & safe) units += 4;
    if (by[BISHOP] & diag & safe) units += 3;
    if (by[ROOK] & line & safe) units += 4;
    if (by[QUEEN] & (diag | line) & safe) units += 4;
    // open files next to the king, and missing pawns in front of it
    if (queen || b.bb[c][ROOK])
        for (int f = std::max(0, ek % 8 - 1); f <= std::min(7, ek % 8 + 1); f++)
            if (!(FILEBB[f] & b.bb[them][PAWN])) units += 2;
    U64 shield = KING_A[ek] | (them ? KING_A[ek] >> 8 : KING_A[ek] << 8);
    units += 3 - std::min(3, popc(shield & b.bb[them][PAWN] & PASSED[them][ek]));
    if (!queen) units /= 2;
    return std::min(units * units / 4, 500);
}

static int evaluate(const Board &b) {
    int mg = 0, eg = 0, phase = 0;
    static const int PH[6] = {0, 1, 1, 2, 4, 0}, MOB[6] = {0, 4, 4, 2, 1, 0};
    static const int PASS_MG[8] = {0, 5, 8, 12, 25, 45, 70, 0}, PASS_EG[8] = {0, 12, 18, 35, 60, 100, 160, 0};
    U64 o = b.all();
    U64 att[64], all[2], noKing[2];
    for (int c = 0; c < 2; c++) {
        U64 seen = 0, t = b.bb[c][PAWN];
        while (t) seen |= PAWN_A[c][pop(t)];
        for (int p = KNIGHT; p <= QUEEN; p++) {
            U64 bits = b.bb[c][p];
            while (bits) {
                int s = pop(bits);
                att[s] = p == KNIGHT ? KNIGHT_A[s] : p == BISHOP ? bishopA(s, o) : p == ROOK ? rookA(s, o)
                         : bishopA(s, o) | rookA(s, o);
                seen |= att[s];
            }
        }
        noKing[c] = seen;
        all[c] = seen | KING_A[lsb(b.bb[c][KING])];
    }
    for (int c = 0; c < 2; c++) {
        int sign = c ? -1 : 1, m = 0, e = 0;
        U64 theirPawnAtk = 0, t = b.bb[c ^ 1][PAWN];
        while (t) theirPawnAtk |= PAWN_A[c ^ 1][pop(t)];
        for (int p = 0; p < 5; p++) {
            U64 bits = b.bb[c][p];
            while (bits) {
                int s = pop(bits), idx = c ? s : s ^ 56, f = s % 8, rank = c ? 7 - s / 8 : s / 8;
                m += VAL_MG[p] + PST[p][idx]; e += VAL_EG[p] + (p == PAWN ? 0 : PST[p][idx]);
                phase += PH[p];
                if (p == PAWN) {
                    if (!(PASSED[c][s] & b.bb[c ^ 1][PAWN])) { m += PASS_MG[rank]; e += PASS_EG[rank]; }
                    if (!(ADJ[f] & b.bb[c][PAWN])) { m -= 12; e -= 10; }
                    if (popc(FILEBB[f] & b.bb[c][PAWN]) > 1) { m -= 8; e -= 14; }
                    continue;
                }
                U64 a = att[s];
                int mob = popc(a & ~b.occ[c] & ~theirPawnAtk);
                m += MOB[p] * (mob - 4); e += MOB[p] * (mob - 4);
                if (p == ROOK && !(FILEBB[f] & b.bb[c][PAWN])) { m += (FILEBB[f] & b.bb[c ^ 1][PAWN]) ? 15 : 30; e += 8; }
            }
        }
        if (popc(b.bb[c][BISHOP]) >= 2) { m += 30; e += 45; }
        int danger = kingDanger(b, c, att, all, noKing);
        m += danger; e += danger / 8;
        // pawns sheltering our own king
        int k = lsb(b.bb[c][KING]), ki = c ? k : k ^ 56;
        U64 shield = KING_A[k] | (c ? KING_A[k] >> 8 : KING_A[k] << 8);
        m += 10 * std::min(3, popc(shield & b.bb[c][PAWN] & PASSED[c][k]));
        m += KMG[ki]; e += KEG[ki];
        mg += sign * m; eg += sign * e;
    }
    phase = std::min(phase, 24);
    int score = (mg * phase + eg * (24 - phase)) / 24;
    return (b.side ? -score : score) + 12;
}

// ---------- search ----------
struct Entry { U64 key; int16_t score; int8_t depth, flag; Move move; };
static std::vector<Entry> TT(1 << 22);
static std::atomic<bool> STOP{false};
static std::vector<U64> HIST;   // keys of earlier positions, for repetitions
static int HISTORY[2][64][64];
static Move KILLER[MAXPLY + 2][2];
static U64 NODES;
static std::chrono::steady_clock::time_point START;
static long LIMIT_MS;
static std::atomic<bool> CAN_STOP{false};
static Move ROOT_BEST;

static long elapsed() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - START).count();
}
struct Abort {};
static void tick() {
    if ((++NODES & 2047) == 0 && CAN_STOP && (STOP || (LIMIT_MS && elapsed() >= LIMIT_MS))) throw Abort();
}
static int victim(const Board &b, const Move &m) { return b.sq[m.to] >= 0 ? b.sq[m.to] % 8 : PAWN; }
static bool capture(const Board &b, const Move &m) { return b.sq[m.to] >= 0 || (m.to == b.ep && b.sq[m.from] % 8 == PAWN); }

static void score_moves(const Board &b, const List &l, int *s, Move tt, int ply) {
    for (int i = 0; i < l.n; i++) {
        const Move &m = l.m[i];
        if (m == tt) s[i] = 1 << 30;
        else if (capture(b, m)) s[i] = 10000000 + victim(b, m) * 100 - b.sq[m.from] % 8;
        else if (m.promo == QUEEN) s[i] = 9000000;
        else if (m == KILLER[ply][0]) s[i] = 8000000;
        else if (m == KILLER[ply][1]) s[i] = 7999999;
        else s[i] = HISTORY[b.side][m.from][m.to];
    }
}
static Move pick(List &l, int *s, int i) {
    int best = i;
    for (int j = i + 1; j < l.n; j++) if (s[j] > s[best]) best = j;
    std::swap(l.m[i], l.m[best]); std::swap(s[i], s[best]);
    return l.m[i];
}

static int quiesce(const Board &b, int alpha, int beta, int ply) {
    tick();
    bool check = b.inCheck();
    if (ply >= MAXPLY) {
        if (check) {
            List ev; b.gen(ev, false);
            for (int i = 0; i < ev.n; i++) { Board c = b; if (c.make(ev.m[i])) return evaluate(b); }
            return -MATE + ply;
        }
        return evaluate(b);
    }
    int best = -INF, stand = 0;
    if (!check) {
        best = stand = evaluate(b);
        if (best >= beta) return best;
        alpha = std::max(alpha, best);
    }
    List l; b.gen(l, !check);
    int s[256]; score_moves(b, l, s, Move(), ply);
    int legal = 0;
    for (int i = 0; i < l.n; i++) {
        Move m = pick(l, s, i);
        if (!check && m.promo == NONE && stand + VAL_EG[victim(b, m)] + 200 < alpha) continue;
        Board c = b;
        if (!c.make(m)) continue;
        legal++;
        int v = -quiesce(c, -beta, -alpha, ply + 1);
        if (v > best) { best = v; if (v > alpha) { alpha = v; if (v >= beta) break; } }
    }
    if (check && !legal) return -MATE + ply;
    return best;
}

static int search(const Board &b, int depth, int alpha, int beta, int ply, bool canNull) {
    bool check = b.inCheck();
    if (check) depth++;
    if (depth <= 0 || ply >= MAXPLY) return quiesce(b, alpha, beta, ply);
    tick();
    if (ply) {
        int n = HIST.size();
        for (int i = n - 2; i >= 0 && i >= n - b.half; i -= 2) if (HIST[i] == b.key) return 0;
        if (b.half >= 100 && !check) return 0;
        if (!(b.bb[0][PAWN] | b.bb[1][PAWN] | b.bb[0][ROOK] | b.bb[1][ROOK] | b.bb[0][QUEEN] | b.bb[1][QUEEN])
            && popc(b.all()) <= 3) return 0;
    }
    Entry &e = TT[b.key & (TT.size() - 1)];
    Move ttMove;
    bool pv = beta - alpha > 1;
    if (e.key == b.key) {
        ttMove = e.move;
        if (ply && !pv && e.depth >= depth) {
            int v = e.score;
            if (v > MATE - 500) v -= ply; else if (v < -MATE + 500) v += ply;
            if (e.flag == 0 || (e.flag == 1 && v >= beta) || (e.flag == 2 && v <= alpha)) return v;
        }
    }
    int stat = check ? -INF : evaluate(b);
    if (!pv && !check && std::abs(beta) < MATE - 500) {
        if (depth <= 6 && stat - 90 * depth >= beta) return stat;
        U64 pieces = b.occ[b.side] & ~(b.bb[b.side][PAWN] | b.bb[b.side][KING]);
        if (canNull && depth >= 3 && stat >= beta && pieces) {
            Board c = b; c.makeNull();
            HIST.push_back(b.key);
            int v = -search(c, depth - 3 - depth / 4, -beta, -beta + 1, ply + 1, false);
            HIST.pop_back();
            if (v >= beta) return beta;
        }
    }
    List l; b.gen(l, false);
    int s[256]; score_moves(b, l, s, ttMove, ply);
    int best = -INF, legal = 0, start = alpha;
    Move bestMove;
    HIST.push_back(b.key);
    for (int i = 0; i < l.n; i++) {
        Move m = pick(l, s, i);
        bool quiet = !capture(b, m) && m.promo == NONE;
        Board c = b;
        if (!c.make(m)) continue;
        legal++;
        bool gives = c.inCheck();
        if (!pv && !check && !gives && quiet && best > -MATE + 500 && depth <= 4 && legal > 4 + depth * depth) continue;
        int v;
        if (legal == 1) v = -search(c, depth - 1, -beta, -alpha, ply + 1, true);
        else {
            int r = 0;
            if (depth >= 3 && legal > 3 && quiet && !check && !gives) {
                r = int(0.75 + std::log(depth) * std::log(legal) / 2.25);
                if (pv) r--;
                r = std::max(0, std::min(r, depth - 2));
            }
            v = -search(c, depth - 1 - r, -alpha - 1, -alpha, ply + 1, true);
            if (v > alpha && r) v = -search(c, depth - 1, -alpha - 1, -alpha, ply + 1, true);
            if (v > alpha && v < beta) v = -search(c, depth - 1, -beta, -alpha, ply + 1, true);
        }
        if (v > best) {
            best = v; bestMove = m;
            if (v > alpha) {
                alpha = v;
                if (!ply) ROOT_BEST = m;
                if (v >= beta) {
                    if (quiet) {
                        if (!(KILLER[ply][0] == m)) { KILLER[ply][1] = KILLER[ply][0]; KILLER[ply][0] = m; }
                        int &h = HISTORY[b.side][m.from][m.to];
                        h += depth * depth;
                        if (h > 1000000) for (auto &a : HISTORY) for (auto &x : a) for (auto &y : x) y /= 2;
                    }
                    break;
                }
            }
        }
    }
    HIST.pop_back();
    if (!legal) return check ? -MATE + ply : 0;
    int store = best;
    if (store > MATE - 500) store += ply; else if (store < -MATE + 500) store -= ply;
    e = {b.key, int16_t(store), int8_t(std::min(depth, 127)),
         int8_t(best >= beta ? 1 : best > start ? 0 : 2), bestMove};
    return best;
}

static void think(Board b, long ms, int maxDepth, bool isInfinite) {
    START = std::chrono::steady_clock::now();
    LIMIT_MS = ms; NODES = 0; CAN_STOP = false;
    std::memset(KILLER, 0, sizeof KILLER);
    for (auto &a : HISTORY) for (auto &x : a) for (auto &y : x) y /= 8;
    Move best;
    { List l; b.gen(l, false);
      for (int i = 0; i < l.n && !best.ok(); i++) { Board c = b; if (c.make(l.m[i])) best = l.m[i]; } }
    size_t base = HIST.size();
    int score = 0;
    try {
        for (int depth = 1; depth <= maxDepth && best.ok(); depth++) {
            int window = 30, alpha = depth >= 5 ? score - window : -INF, beta = depth >= 5 ? score + window : INF;
            while (true) {
                ROOT_BEST = Move();
                int v = search(b, depth, alpha, beta, 0, false);
                if (v <= alpha) {
                    if (alpha <= -INF || window > 1000) { alpha = -INF; if (v <= -INF) { score = v; break; } }
                    else { window *= 3; alpha = std::max(-INF, v - window); }
                } else if (v >= beta) {
                    if (ROOT_BEST.ok()) best = ROOT_BEST;
                    if (beta >= INF || window > 1000) { beta = INF; if (v >= INF) { score = v; break; } }
                    else { window *= 3; beta = std::min(INF, v + window); }
                } else { score = v; break; }
            }
            if (ROOT_BEST.ok()) best = ROOT_BEST;
            CAN_STOP = true;
            std::cout << "info depth " << depth << " score ";
            if (std::abs(score) > MATE - 500) std::cout << "mate " << (score > 0 ? 1 : -1) * ((MATE - std::abs(score) + 1) / 2);
            else std::cout << "cp " << score;
            std::cout << " nodes " << NODES << " time " << elapsed() << " pv " << best.uci() << std::endl;
            if (LIMIT_MS && elapsed() > LIMIT_MS / 2) break;
            if (std::abs(score) > MATE - 500 && depth >= 8 && !isInfinite) break;
        }
    } catch (Abort &) {
        if (ROOT_BEST.ok()) best = ROOT_BEST;
        HIST.resize(base);
    }
    if (isInfinite) {
        while (!STOP.load()) std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    std::cout << "bestmove " << best.uci() << std::endl;
}

static bool play(Board &b, const std::string &text) {
    List l; b.gen(l, false);
    for (int i = 0; i < l.n; i++) {
        if (l.m[i].uci() == text) {
            Board c = b;
            if (!c.make(l.m[i])) return false;
            HIST.push_back(b.key);
            b = c;
            return true;
        }
    }
    return false;
}

int main() {
    init();
    const std::string START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    Board b; b.set(START_FEN);
    std::thread worker;
    bool infinite = false;
    auto halt = [&] { if (worker.joinable()) { STOP = true; worker.join(); } STOP = false; };
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string cmd, w;
        in >> cmd;
        if (cmd == "uci") std::cout << "id name Botless C++\nid author you\nuciok" << std::endl;
        else if (cmd == "isready") std::cout << "readyok" << std::endl;
        else if (cmd == "ucinewgame") { halt(); std::fill(TT.begin(), TT.end(), Entry{}); std::memset(HISTORY, 0, sizeof HISTORY); }
        else if (cmd == "position") {
            halt(); HIST.clear();
            if (!(in >> w)) continue;
            if (w == "startpos") { b.set(START_FEN); in >> w; }
            else if (w == "fen") {
                std::string fen, part;
                while (in >> part && part != "moves") fen += part + " ";
                Board tmp; tmp.set(fen);
                if (tmp.bb[0][KING] && tmp.bb[1][KING]) b = tmp;
                else continue;
                w = part;
            } else continue;
            while (in >> w) if (w != "moves") play(b, w);
        } else if (cmd == "go") {
            halt();
            long movetime = 0, wt = 0, bt = 0, wi = 0, bi = 0; int depth = 64; infinite = false;
            while (in >> w) {
                if (w == "movetime") in >> movetime; else if (w == "wtime") in >> wt; else if (w == "btime") in >> bt;
                else if (w == "winc") in >> wi; else if (w == "binc") in >> bi; else if (w == "depth") in >> depth;
                else if (w == "infinite") infinite = true;
            }
            if (movetime) movetime = std::max(10L, movetime - 30);
            else if (wt || bt) { long left = b.side ? bt : wt, inc = b.side ? bi : wi; movetime = std::max(20L, std::min(left / 25 + inc * 7 / 10, left / 2)); }
            else if (depth == 64 && !infinite) movetime = 3000;
            worker = std::thread(think, b, movetime, depth, infinite);
        } else if (cmd == "stop") halt();
        else if (cmd == "perft") { int d = 0; if ((in >> d) && d > 0) std::cout << perft(b, d) << std::endl; else std::cout << 0 << std::endl; }
        else if (cmd == "quit") break;
    }
    if (worker.joinable()) { if (infinite) STOP = true; worker.join(); }
}
