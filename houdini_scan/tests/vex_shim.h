// Minimal VEX runtime in C++ so the .vfl files can be type checked and executed without Houdini. Not vcc.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <map>
#include <string>
#include <vector>
using std::string;
struct vector_ { float x = 0, y = 0, z = 0; };
typedef vector_ V;
inline V operator+(V a, V b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V operator-(V a, V b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V operator-(V a) { return {-a.x, -a.y, -a.z}; }
inline V operator*(V a, float k) { return {a.x * k, a.y * k, a.z * k}; }
inline V operator*(float k, V a) { return a * k; }
inline V operator/(V a, float k) { return {a.x / k, a.y / k, a.z / k}; }
inline V& operator+=(V& a, V b) { return a = a + b; }
inline V& operator-=(V& a, V b) { return a = a - b; }
inline V& operator*=(V& a, float k) { return a = a * k; }
inline V set(float x, float y, float z) { return {x, y, z}; }
inline float dot(V a, V b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V cross(V a, V b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
inline float length(V a) { return std::sqrt(dot(a, a)); }
inline float distance(V a, V b) { return length(a - b); }
inline V normalize(V a) { float l = length(a); return l > 0 ? a / l : a; }
inline float lerp(float a, float b, float t) { return a + (b - a) * t; }
inline V lerp(V a, V b, float t) { return a + (b - a) * t; }
inline float clamp(float x, float a, float b) { return std::min(std::max(x, a), b); }
inline int clamp(int x, int a, int b) { return std::min(std::max(x, a), b); }
inline float max(float a, float b) { return a > b ? a : b; }
inline float min(float a, float b) { return a < b ? a : b; }
inline int max(int a, int b) { return a > b ? a : b; }
inline float smooth(float a, float b, float x) { float t = clamp((x - a) / (b - a), 0.f, 1.f); return t * t * (3 - 2 * t); }
inline float radians(float d) { return d * 0.017453292f; }
inline float rint_(float x) { return std::rint(x); }
inline float rand(V s) {
    unsigned h = 2166136261u;
    for (float f : {s.x, s.y, s.z}) { unsigned u; memcpy(&u, &f, 4); h = (h ^ u) * 16777619u; h ^= h >> 15; h *= 2246822519u; h ^= h >> 13; }
    return (h >> 8) / 16777216.f;
}
inline V curlnoise(V p) { return {std::sin(p.y * 2 + p.z), std::sin(p.z * 2 + p.x), std::sin(p.x * 2 + p.y)}; }

template <class T> struct Arr : std::vector<T> { using std::vector<T>::vector; T operator[](int i) const { return i >= 0 && i < (int)this->size() ? std::vector<T>::operator[](i) : T(); } };
template <class T> int len(const Arr<T>& a) { return (int)a.size(); }
template <class T> void append(Arr<T>& a, T v) { a.push_back(v); }
template <class... A> Arr<float> array(double a, A... r) { return {(float)a, (float)r...}; }
template <class... A> Arr<string> array(const char* a, A... r) { return {string(a), string(r)...}; }

// ---- geometry: attribute type is fixed by its first use, any later use with another type is an error ----
struct Val { char t = '?'; float f = 0; int i = 0; V v; };
extern int g_errors;
struct Attr { char t; std::map<int, Val> d; };
struct Geo {
    int next = 0; std::vector<int> pts; std::map<string, Attr> a; std::map<string, Val> det;
    int nprim = 0; std::map<int, std::vector<int>> prims;
    void type(const string& n, char t) {
        auto it = a.find(n);
        if (it == a.end()) a[n].t = t;
        else if (it->second.t != t) { if (g_errors++ < 20) printf("TYPE MISMATCH attribute %s: %c vs %c\n", n.c_str(), it->second.t, t); }
    }
    int add() { pts.push_back(next); return next++; }
    void kill(int p) { pts.erase(std::remove(pts.begin(), pts.end(), p), pts.end()); for (auto& q : prims) { auto& w = q.second; w.erase(std::remove(w.begin(), w.end(), p), w.end()); } }
};
inline Val mk(float f) { Val v; v.t = 'f'; v.f = f; return v; }
inline Val mk(double f) { return mk((float)f); }
inline Val mk(int i) { Val v; v.t = 'i'; v.i = i; return v; }
inline Val mk(V x) { Val v; v.t = 'v'; v.v = x; return v; }
struct Get {  // VEX picks point() by the type it is assigned to
    Geo* g; string n; int p; bool det;
    Val get(char t) const {
        if (!g) return {};
        if (det) { auto it = g->det.find(n); if (it == g->det.end()) { if (g_errors++ < 20) printf("MISSING detail %s\n", n.c_str()); return {}; } return it->second; }
        auto it = g->a.find(n);
        if (it == g->a.end()) return {};
        g->type(n, t);
        auto d = it->second.d.find(p); return d == it->second.d.end() ? Val() : d->second;
    }
    operator float() const { return get('f').f; }
    operator int() const { return get('i').i; }
    operator V() const { return get('v').v; }
};
extern Geo* g_in[4];
extern std::map<string, Geo*> g_op;
extern std::map<string, Val> g_ch;
extern std::map<string, string> g_chs;
struct Kill { int p; }; extern std::vector<int> g_kill, g_killprim;
inline Geo* geo(int i) { return g_in[i]; }
inline int haspointattrib(int g, const string& n) { return g_in[g] && g_in[g]->a.count(n); }
inline Geo* geo(const string& s) { if (!g_op.count(s) && g_errors++ < 20) printf("NO GEOMETRY %s\n", s.c_str()); return g_op[s]; }
template <class G> Get point(G g, const string& n, int p) { return {geo(g), n, p, false}; }
template <class G> Get detail(G g, const string& n, int) { return {geo(g), n, 0, true}; }
template <class G> int npoints(G g) { return geo(g) ? (int)geo(g)->pts.size() : 0; }
inline Val chv_(const string& n, char t) { auto it = g_ch.find(n); if (it == g_ch.end() || it->second.t != t) { if (g_errors++ < 20) printf("BAD PARM %s\n", n.c_str()); return {}; } return it->second; }
inline float chf(const string& n) { return chv_(n, 'f').f; }
inline int chi(const string& n) { return chv_(n, 'i').i; }
inline V chv(const string& n) { return chv_(n, 'v').v; }
inline string chs(const string& n) { if (!g_chs.count(n) && g_errors++ < 20) printf("BAD PARM %s\n", n.c_str()); return g_chs[n]; }
extern Geo* g_out;
inline int addpoint(int, V p) { int i = g_out->add(); g_out->type("P", 'v'); g_out->a["P"].d[i] = mk(p); return i; }
template <class T> void setpointattrib(int, const string& n, int p, T v) { Val x = mk(v); g_out->type(n, x.t); g_out->a[n].d[p] = x; }
template <class T> void addpointattrib(int, const string& n, T v) { g_out->type(n, mk(v).t); }
inline void removepoint(int, int p) { g_kill.push_back(p); }
inline void removeprim(int, int p, int) { g_killprim.push_back(p); }
inline void setprimintrinsic(int, const char*, int, int) {}
inline int addprim(int, const char*) { return g_out->nprim++; }
inline void addvertex(int, int prim, int p) { g_out->prims[prim].push_back(p); }
inline Arr<int> primpoints(int g, int p) { Arr<int> r; for (int i : g_in[g]->prims[p]) r.push_back(i); return r; }
struct Find {
    Arr<int> all; int w;
    operator int() const { return w < (int)all.size() ? all[w] : -1; }
    operator Arr<int>() const { return all; }
};
inline Find findattribval(int g, const char*, const string& n, int v, int w = 0) {
    Find f; f.w = w; Geo* q = g_in[g]; if (!q || !q->a.count(n)) return f;
    q->type(n, 'i'); static std::map<Geo*, int> dummy;
    for (int p : q->pts) { auto it = q->a[n].d.find(p); if (it != q->a[n].d.end() && it->second.i == v) f.all.push_back(p); }
    return f;
}
