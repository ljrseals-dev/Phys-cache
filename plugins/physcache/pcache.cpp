// physcache: FTLC provider plugin for .pcache files (UNTESTED against a real FTLC build).
// Add `#include "physcache/pcache.cpp"` to plugins/ftlc_plugins.inc, then `sh plugins/build.sh`.
#include "plugin/plugin.h"

#include <cerrno>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <sstream>
#include <string>
#include <string_view>
#include <vector>

namespace Ftl::Plugins::PhysCache {
using namespace Ftl::Plugin;

struct Entry {
    std::string type, name, raw;
    unsigned long long cost = 0, deps = 0, bytes = 0, used = 0;
};

static bool is_ident(std::string_view s) {
    if (s.empty()) return false;
    unsigned char c0 = static_cast<unsigned char>(s[0]);
    if (!(std::isalpha(c0) || c0 == '_')) return false;
    for (char c : s) {
        unsigned char u = static_cast<unsigned char>(c);
        if (!(std::isalnum(u) || u == '_')) return false;
    }
    return true;
}

static std::string cxx_string(std::string_view s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        switch (c) {
            case '\\': out += "\\\\"; break;
            case '"':  out += "\\\""; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20 || c >= 0x7f) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\x%02x", c);
                    out += buf;
                    out += "\"\"";  // stop hex escape swallowing the next char
                } else out += static_cast<char>(c);
        }
    }
    return out + "\"";
}

static bool parse_u64(const std::string& s, unsigned long long& out) {
    if (s.empty() || s[0] == '-') return false;
    char* end = nullptr;
    errno = 0;
    unsigned long long v = std::strtoull(s.c_str(), &end, 10);
    if (errno || !end || *end) return false;
    out = v;
    return true;
}
static bool parse_i64(const std::string& s, long long& out) {
    if (s.empty()) return false;
    char* end = nullptr;
    errno = 0;
    long long v = std::strtoll(s.c_str(), &end, 10);
    if (errno || !end || *end) return false;
    out = v;
    return true;
}
static bool parse_f64(const std::string& s, double& out) {
    if (s.empty()) return false;
    char* end = nullptr;
    errno = 0;
    double v = std::strtod(s.c_str(), &end);
    if (errno || !end || *end || v != v) return false;  // rejects NaN, overflow
    out = v;
    return true;
}

static void provide(const FileIn& in, Out& out) {
    std::string text(in.bytes.data(), in.bytes.size());
    std::istringstream stream(text);
    std::vector<Entry> entries;
    std::string line;

    while (std::getline(stream, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty() || line[0] == '#') continue;
        std::istringstream ls(line);
        Entry e;
        if (!(ls >> e.type >> e.name >> e.raw)) {
            in.error(0, "physcache: expected: <type> <name> <value> [cost deps bytes used]");
            return;
        }
        if (!is_ident(e.name)) { in.error(0, "physcache: name must be a valid C++ identifier"); return; }
        std::string tok;
        if (ls >> tok && !parse_u64(tok, e.cost))  { in.error(0, "physcache: cost_ns must be an unsigned integer"); return; }
        if (ls >> tok && !parse_u64(tok, e.deps))  { in.error(0, "physcache: deps must be an unsigned integer"); return; }
        if (ls >> tok && !parse_u64(tok, e.bytes)) { in.error(0, "physcache: bytes must be an unsigned integer"); return; }
        if (ls >> tok && !parse_u64(tok, e.used))  { in.error(0, "physcache: last_used must be an unsigned integer"); return; }
        entries.push_back(std::move(e));
    }

    std::string code =
        "namespace pcache {\n"
        "struct Entry {\n  const char* key;\n  const char* type;\n  double number;\n"
        "  unsigned long long cost_ns;\n  unsigned long long deps;\n"
        "  unsigned long long bytes;\n  unsigned long long last_used;\n};\n";

    std::string decls;
    std::string rows;
    for (const Entry& e : entries) {
        double number = 0.0;
        if (e.type == "int") {
            long long v;
            if (!parse_i64(e.raw, v)) { in.error(0, "physcache: int value is not a 64-bit integer"); return; }
            number = static_cast<double>(v);
            decls += "inline constexpr long long " + e.name + " = " + std::to_string(v) + "LL;\n";
        } else if (e.type == "double") {
            if (!parse_f64(e.raw, number)) { in.error(0, "physcache: double value is not a finite number"); return; }
            char num[64];
            std::snprintf(num, sizeof num, "%.17g", number);
            std::string lit = num;
            if (lit.find_first_of(".eE") == std::string::npos) lit += ".0";
            decls += "inline constexpr double " + e.name + " = " + lit + ";\n";
        } else if (e.type == "bool") {
            if (e.raw != "true" && e.raw != "false") { in.error(0, "physcache: bool must be true or false"); return; }
            number = (e.raw == "true") ? 1.0 : 0.0;
            decls += "inline constexpr bool " + e.name + " = " + e.raw + ";\n";
        } else if (e.type == "string") {
            decls += "inline constexpr const char* " + e.name + " = " + cxx_string(e.raw) + ";\n";
        } else {
            in.error(0, "physcache: type must be int, double, bool or string");
            return;
        }
        char num[64];
        std::snprintf(num, sizeof num, "%.17g", number);
        rows += "  {" + cxx_string(e.name) + ", " + cxx_string(e.type) + ", " + num + ", " +
                std::to_string(e.cost) + "ULL, " + std::to_string(e.deps) + "ULL, " +
                std::to_string(e.bytes) + "ULL, " + std::to_string(e.used) + "ULL},\n";
    }

    // A zero-length array is ill-formed, so an empty file gets one inert slot.
    if (entries.empty()) code += "inline constexpr Entry entries[1] = {};\n";
    else code += "inline constexpr Entry entries[] = {\n" + rows + "};\n";
    code += "inline constexpr unsigned long long count = " + std::to_string(entries.size()) + "ULL;\n";
    code += decls + "}\n";
    out.declare(code);
}

}  // namespace Ftl::Plugins::PhysCache

FTLC_PLUGIN({
    .name = "physcache",
    .providers = {".pcache"},
    .provide = Ftl::Plugins::PhysCache::provide,
});
