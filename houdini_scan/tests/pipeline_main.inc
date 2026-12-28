// Drives the translated .vfl files the way the Houdini network does. argv: control.txt parms.txt first start end
#include <fstream>
#include <iostream>
#include <set>
#include <sstream>
static std::map<string, std::map<string, Val>> P; static std::map<string, std::map<string, string>> PS;
static void use(const string& k) { if (!P.count(k)) { printf("NO PARMS %s\n", k.c_str()); g_errors++; } g_ch = P[k]; g_chs = PS[k]; }
static void flush(Geo& g) { for (int p : g_kill) g.kill(p); for (int p : g_killprim) g.prims.erase(p); g_kill.clear(); g_killprim.clear(); }
template <class F> void points(F f, Geo& in, Geo* second, float fr) {   // Run Over = Points, writes in place (reads see a copy)
    Geo src = in; g_in[0] = &src; g_in[1] = second; g_out = &in; std::vector<int> l = src.pts;
    for (int p : l) f(p, fr, 1.f / 60.f); flush(in);
}
static void setpointattrib_to(Geo& g, const string& n, int p, Val v) { g.type(n, v.t); g.a[n].d[p] = v; }
static float D(V p, int i) { float s = 0.70710678f; V c = p - V{0.5f, 0, 0};
    const float n[8][2] = {{1,0},{s,s},{0,1},{-s,s},{-1,0},{-s,-s},{0,-1},{s,-s}};
    return i < 8 ? c.x * n[i][0] + c.z * n[i][1] - (i % 2 ? 9.963135f : 11.5f) : (i == 8 ? -p.y : p.y - 8.f); }
static float outside(V p) { float m = -1e9; for (int i = 0; i < 10; i++) m = max(m, D(p, i)); return m; }
static std::map<string, std::set<string>> KEEP;
static void keep(Geo& g, const string& cache) {   // the attribdelete before each File Cache
    for (auto it = g.a.begin(); it != g.a.end();) if (it->first == "P" || KEEP[cache].count(it->first)) ++it; else it = g.a.erase(it); }
static int units() {   // small hand-made cases that random particles rarely hit; returns the number of failures
    int bad = 0;
    { Geo hits, none; use("04_wall_map_spawn");          // three hits in voxel 7, one in voxel 9, all in one frame
      for (int k : {7, 7, 9, 7}) { int p = hits.add(); setpointattrib_to(hits, "vkey", p, mk(k)); setpointattrib_to(hits, "hit_energy", p, mk(0.5f)); setpointattrib_to(hits, "hitN", p, mk(V{0, 1, 0})); }
      points(n04_wall_map_spawn::run, hits, &none, 10); if (hits.pts.size() != 2 || hits.a["hit_count"].d[0].i != 3) { bad++; printf("UNIT 04\n"); } }
    { Geo m; use("06_cam_safety_fade:map"); g_ch["eye"] = mk(V{0, 2, 0});   // wall points 0.3, 1.0 and 3 m away
      for (float d : {0.3f, 1.0f, 3.0f}) { int p = m.add(); setpointattrib_to(m, "P", p, mk(V{d, 2, 0})); setpointattrib_to(m, "surfN", p, mk(V{-1, 0, 0})); setpointattrib_to(m, "map_strength", p, mk(1.f)); setpointattrib_to(m, "pulse_val", p, mk(0.f)); }
      points(n06_cam_safety_fade::run, m, nullptr, 10); auto& t = m.a["tf24_alpha"].d;
      if (m.pts.size() != 2 || !(t[1].f > 0.05f && t[1].f < 0.95f * t[2].f)) { bad++; printf("UNIT 06\n"); } }
    { Geo m; use("07_wide_view"); g_ch["eye"] = mk(V{0, 30, 20}); g_ch["ceiling_gain"] = mk(0.f); g_ch["back_wall_gain"] = mk(0.5f); g_ch["width_scale"] = mk(3.f);
      V at[] = {{0, 8, 0}, {0, 0, 0}, {0, 2, 11.5f}, {0, 2, -11.5f}}, n[] = {{0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}};   // ceiling, floor, near wall, far wall
      for (int i = 0; i < 4; i++) { int p = m.add(); setpointattrib_to(m, "P", p, mk(at[i])); setpointattrib_to(m, "surfN", p, mk(n[i])); setpointattrib_to(m, "Cd", p, mk(V{0, 1, 0})); setpointattrib_to(m, "tf24_alpha", p, mk(0.4f)); setpointattrib_to(m, "pscale", p, mk(0.01f)); }
      points(n07_wide_view::run, m, nullptr, 10); auto& t = m.a["tf24_alpha"].d; auto near = [](float a, float b) { return std::fabs(a - b) < 1e-5f; };
      if (m.pts.size() != 3 || !near(t[1].f, 0.4f) || !near(t[2].f, 0.2f) || !near(t[3].f, 0.4f) || !near(m.a["pscale"].d[1].f, 0.03f)) { bad++; printf("UNIT 07\n"); } }
    for (int mode = 0; mode < 2; mode++) { Geo m; use("07_wide_view"); g_ch["eye"] = mk(V{0, 10, 11}); if (mode) g_ch["wall_graze"] = mk(0.3f); else g_ch["near_fade_m"] = mk(4.f);   // flying over a wall
      V at[] = {{0, 8, 11.5f}, {0, 2, -11.5f}}, n[] = {{0, 0, -1}, {0, 0, 1}};   // the wall below, the far wall
      for (int i = 0; i < 2; i++) { int p = m.add(); setpointattrib_to(m, "P", p, mk(at[i])); setpointattrib_to(m, "surfN", p, mk(n[i])); setpointattrib_to(m, "Cd", p, mk(V{0, 1, 0})); setpointattrib_to(m, "tf24_alpha", p, mk(0.4f)); }
      points(n07_wide_view::run, m, nullptr, 10); auto& t = m.a["tf24_alpha"].d; if (!(t[0].f < 0.37f) || std::fabs(t[1].f - 0.4f) > 1e-5f) { bad++; printf("UNIT 07 launch %d %g %g\n", mode, t[0].f, t[1].f); } }
    for (int mode = 0; mode < 5; mode++) { Geo c, l; use("06_cam_safety_fade:flow"); g_ch["eye"] = mk(V{0, 2, 0});   // exposure: 0 silence, 1 loud, 2 old scene without ctrl, 3 silence in the intro, 4 silence after it
      for (int i = 0; i < 2; i++) { int p = c.add(); setpointattrib_to(c, "flow_loud", p, mk((float)i)); setpointattrib_to(c, "time_s", p, mk(mode == 4 ? 5.f : 1.f)); }
      if (mode > 2) { g_ch["intro_floor"] = mk(0.3f); g_ch["intro_end_s"] = mk(4.f); }
      Geo* was = g_op.count(g_chs["ctrl"]) ? g_op[g_chs["ctrl"]] : nullptr; string key = g_chs["ctrl"]; g_op[key] = &c; if (mode == 2) g_chs["ctrl"] = "";
      int p = l.add(); setpointattrib_to(l, "P", p, mk(V{5, 2, 0})); setpointattrib_to(l, "Alpha", p, mk(0.5f));
      points(n06_cam_safety_fade::run, l, nullptr, mode == 1 ? 2 : 1); float r = l.a["tf24_alpha"].d[p].f, want = 0.5f * (mode == 1 || mode == 2 ? 1.f : g_ch[mode == 3 ? "intro_floor" : "flow_floor"].f);
      if (std::fabs(r - want) > 1e-4f) { bad++; printf("UNIT 06 exposure %d: %g, not %g\n", mode, r, want); } if (was) g_op[key] = was; else g_op.erase(key); }
    for (int mode = 0; mode < 4; mode++) { Geo l; use("02_trail_cleanup");   // 0 clean, 1 other id, 2 skipped frames, 3 jump
      for (int i = 0; i < 10; i++) { bool late = i >= 5; int p = l.add(); setpointattrib_to(l, "P", p, mk(V{0.05f * i + (mode == 3 && late ? 9 : 0), 0, 0})); setpointattrib_to(l, "id", p, mk(mode == 1 && late ? 2 : 1));
          setpointattrib_to(l, "sample_frame", p, mk((float)(i + (mode == 2 && late ? 6 : 0)))); setpointattrib_to(l, "bright", p, mk(0.5f)); l.prims[0].push_back(p); }
      l.nprim = 1; Geo src = l; g_in[0] = &src; g_in[1] = nullptr; g_out = &l; n02_trail_cleanup::run(0, 20, 1.f / 60.f); flush(l);
      if (l.prims.size() != (mode ? 2u : 1u)) { bad++; printf("UNIT 02 mode %d: %zu lines\n", mode, l.prims.size()); } }
    return bad;
}
int main(int argc, char** argv) {
    Geo ctrl; { std::ifstream f(argv[1]); string line; while (std::getline(f, line)) { std::istringstream s(line); string kind, name; s >> kind >> name;
        if (kind == "d") { float v; s >> v; ctrl.det[name] = mk(v); }
        else if (kind == "f") { ctrl.type(name, 'f'); float v; int i = 0; while (s >> v) ctrl.a[name].d[i++] = mk(v); if ((int)ctrl.pts.size() < i) while ((int)ctrl.pts.size() < i) ctrl.add(); }
        else { ctrl.type(name, 'v'); V v; int i = 0; while (s >> v.x >> v.y >> v.z) ctrl.a[name].d[i++] = mk(v); } } }
    { std::ifstream f(argv[2]); string key, t, name; while (f >> key >> t >> name) {
        if (t == "f") { float v; f >> v; P[key][name] = mk(v); } else if (t == "i") { int v; f >> v; P[key][name] = mk(v); }
        else if (t == "v") { V v; f >> v.x >> v.y >> v.z; P[key][name] = mk(v); } else { string v; f >> v; PS[key][name] = v; P[key]; } } }
    g_errors += units();
    int first = atoi(argv[3]), start = atoi(argv[4]), end = atoi(argv[5]);
    { std::ifstream f(argv[6]); string c, n; while (f >> c >> n) KEEP[c].insert(n); }
    g_op["op:/obj/tf24/CTRL"] = &ctrl;
    Geo sim, map; std::map<int, float> age; std::vector<Geo> hist, flow; long id = 0;
    long born = 0, born_omni = 0; int hits_total = 0, bad_hit = 0, first_hit = -1, corner = 0; float worst = -1e9, worst_hit = 0, wrongN = 0; std::map<int, int> surf;
    long alive_sum = 0, curves = 0, dup = 0, strokes = 0, warp = 0, layer_bad = 0; float taper_bad = 0, stroke_out = -1e9, stroke_off = 0; size_t max_alive = 0;
    float pulse_max = 0; int nframes = 0;
    for (int fr = first; fr <= end; fr++) {
        // POP Source: births
        Geo births; g_in[0] = nullptr; g_in[1] = &ctrl; g_out = &births; use("00a_emit_spawn"); { Geo none; g_in[0] = &none; n00a_emit_spawn::run(0, fr, 1.f / 60.f); }
        for (int p : births.pts) { born++; born_omni += births.a["omni"].d[p].i; int q = sim.add(); for (auto& a : births.a) { sim.type(a.first, a.second.t); if (a.first != "Frame") sim.a[a.first].d[q] = a.second.d[p]; }
            sim.type("id", 'i'); sim.a["id"].d[q] = mk((int)id++); sim.type("age", 'f'); sim.a["age"].d[q] = mk(0.f); }
        use("00b_flow_advect"); points(n00b_flow_advect::run, sim, nullptr, fr);
        use("01_octa_hit"); points(n01_octa_hit::run, sim, nullptr, fr);
        std::vector<int> l = sim.pts;
        for (int p : l) {
            V pos = sim.a["P"].d[p].v; worst = max(worst, outside(pos));
            if (sim.a["hit_step"].d[p].i) { hits_total++; if (first_hit < 0) first_hit = fr; V h = sim.a["hitP"].d[p].v, n = sim.a["hitN"].d[p].v; int s = sim.a["hit_surf"].d[p].i; surf[s]++;
                worst_hit = max(worst_hit, std::fabs(D(h, s))); if (outside(h) > 2e-3f) bad_hit++; if (D(h + n * 0.1f, s) > D(h, s)) wrongN++;
                if (dot(sim.a["v"].d[p].v, n) < -1e-3f) corner++; }
            float ag = sim.a["age"].d[p].f + 1.f / 60.f; sim.a["age"].d[p] = mk(ag);
            if (sim.a.count("dead") && sim.a["dead"].d[p].i) { sim.kill(p); for (auto& a : sim.a) a.second.d.erase(p); }
        }
        if (fr >= start) { alive_sum += sim.pts.size(); nframes++; } max_alive = std::max(max_alive, sim.pts.size());
        // hits -> solver (03 + 04, merge) ------------------------------------------------
        Geo pc = sim; keep(pc, "cache_particles");
        Geo hits = pc; use("00d_hits_prepare"); points(n00d_hits_prepare::run, hits, nullptr, fr);
        Geo prev = map, fresh = hits; use("03_wall_map_update"); points(n03_wall_map_update::run, map, &hits, fr);
        use("04_wall_map_spawn"); points(n04_wall_map_spawn::run, fresh, &prev, fr);
        for (int p : fresh.pts) { int q = map.add(); for (auto& a : fresh.a) { auto d = a.second.d.find(p); if (d != a.second.d.end()) { map.type(a.first, a.second.t); map.a[a.first].d[q] = d->second; } } }
        hist.push_back(hits); if (hist.size() > 31) hist.erase(hist.begin());
        Geo sel = pc; use("00c_flow_select"); points(n00c_flow_select::run, sel, nullptr, fr);
        flow.push_back(sel); if (flow.size() > 60) flow.erase(flow.begin());
        for (int p : map.pts) pulse_max = max(pulse_max, map.a["pulse_val"].d[p].f);
        if (fr == start + 60 || fr == end) {
            std::set<int> keys; for (int p : map.pts) if (!keys.insert(map.a["vkey"].d[p].i).second) dup++;
            // Trail SOP, connect as polygons, matched by id; one deliberately warped line is added
            Geo tr; std::map<int, int> prim; for (auto& g : flow) for (int p : g.pts) { int pid = g.a["id"].d[p].i; if (!prim.count(pid)) prim[pid] = tr.nprim++; int q = tr.add();
                for (auto& a : g.a) { auto d = a.second.d.find(p); if (d != a.second.d.end()) { tr.type(a.first, a.second.t); tr.a[a.first].d[q] = d->second; } } tr.prims[prim[pid]].push_back(q); }
            size_t before = tr.prims.size(); int ka = -1, kb = -1; for (auto& q : tr.prims) if (q.second.size() > 20) { if (ka < 0) ka = q.first; else { kb = q.first; break; } }
            if (kb >= 0) { auto& A = tr.prims[ka]; auto& B = tr.prims[kb]; A.insert(A.end(), B.begin(), B.end()); tr.prims.erase(kb); }
            Geo src = tr; g_in[0] = &src; g_in[1] = nullptr; g_out = &tr; use("02_trail_cleanup"); for (auto& q : src.prims) n02_trail_cleanup::run(q.first, fr, 1.f / 60.f); flush(tr);
            curves = tr.prims.size(); printf("curves %zu -> %ld points %zu\n", before, curves, tr.pts.size());
            for (auto& q : tr.prims) for (size_t i = 0; i < q.second.size(); i++) { int p = q.second[i]; float w = tr.a["width"].d[p].f, u = tr.a["curveu"].d[p].f, al = tr.a["Alpha"].d[p].f;
                if (!(w > 0 && u >= 0 && u <= 1 && al >= 0 && al <= 1)) taper_bad++;
                if (i) { int o = q.second[i - 1]; if (distance(tr.a["P"].d[p].v, tr.a["P"].d[o].v) > 0.5f || tr.a["id"].d[p].i != tr.a["id"].d[o].i) warp++; if (tr.a["curveu"].d[o].f >= u) warp++; } }
            Geo st; for (auto& g : hist) for (int p : g.pts) { int q = st.add(); for (auto& a : g.a) { auto d = a.second.d.find(p); if (d != a.second.d.end()) { st.type(a.first, a.second.t); st.a[a.first].d[q] = d->second; } } }
            use("05_wall_strokes"); points(n05_wall_strokes::run, st, nullptr, fr); strokes = st.prims.size();
            for (auto& q : st.prims) for (int p : q.second) { float o = outside(st.a["P"].d[p].v); stroke_out = max(stroke_out, o); stroke_off = max(stroke_off, -o); }
            struct { const char* k; Geo* g; int l; } br[] = {{"06_cam_safety_fade:flow", &tr, 0}, {"06_cam_safety_fade:map", nullptr, 1}, {"06_cam_safety_fade:strokes", &st, 2}};
            Geo mp = map; br[1].g = &mp;
            keep(tr, "cache_flow_curves"); keep(mp, "cache_wall_map"); keep(st, "cache_wall_strokes");
            for (auto& b : br) { use(b.k); g_ch["eye"] = mk(V{2.f, 1.7f, 4.f}); points(n06_cam_safety_fade::run, *b.g, nullptr, fr); double sum[3] = {0, 0, 0};
                for (int p : b.g->pts) { V c = b.g->a["Cd"].d[p].v; float a = b.g->a["tf24_alpha"].d[p].f; sum[0] += c.x * a; sum[1] += c.y * a; sum[2] += c.z * a;
                    if (distance(b.g->a["P"].d[p].v, V{2.f, 1.7f, 4.f}) < 0.5f && a > 0) layer_bad++; }
                if (b.l != 1 && b.g->a.count("pscale")) layer_bad++;
                printf("layer %d rgb %.1f %.1f %.1f\n", b.l, sum[0], sum[1], sum[2]);
                if ((b.l == 0 && (sum[0] <= 0 || sum[1] + sum[2] > 0)) || (b.l == 1 && (sum[0] > 0 || sum[1] <= 0 || sum[2] <= 0)) || (b.l == 2 && (sum[2] <= 0 || sum[0] + sum[1] > 0))) layer_bad++; }
        }
    }
    printf("RESULT omni=%g front=%d errors=%d worst=%g worst_hit=%g bad_hit=%d wrong_n=%g into_wall=%d hits=%d first_hit=%d dup=%ld warp=%ld taper_bad=%g strokes=%ld stroke_out=%g stroke_off=%g layer_bad=%ld pulse=%g map=%zu alive_mean=%ld alive_max=%zu\n",
        born_omni / (double)born, surf[6], g_errors, worst, worst_hit, bad_hit, wrongN, corner, hits_total, first_hit, dup, warp, taper_bad, strokes, stroke_out, stroke_off, layer_bad, pulse_max, map.pts.size(), alive_sum / max(nframes, 1), max_alive);
    printf("SURF"); for (int i = 0; i < 10; i++) printf(" %d", surf[i]); printf("\n");
}
