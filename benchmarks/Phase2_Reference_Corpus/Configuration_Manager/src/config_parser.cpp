#include "config_parser.hpp"
#include <cctype>
#include <cstdlib>
#include <cerrno>
#include <sstream>

namespace cfg {

std::string trim(const std::string &s)
{
    std::size_t b = 0, e = s.size();
    while (b < e && std::isspace(static_cast<unsigned char>(s[b]))) b++;
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1]))) e--;
    return s.substr(b, e - b);
}

bool parse_bool(const std::string &v, bool *out)
{
    if (v == "true" || v == "1" || v == "yes") { *out = true; return true; }
    if (v == "false" || v == "0" || v == "no") { *out = false; return true; }
    return false;
}

bool parse_int(const std::string &v, int *out)
{
    if (v.empty()) return false;
    char *end = nullptr;
    errno = 0;
    long x = std::strtol(v.c_str(), &end, 10);
    if (errno != 0 || *end != '\0') return false;
    if (x < -2147483647L || x > 2147483647L) return false;
    *out = static_cast<int>(x);
    return true;
}

Status parse_text(const std::string &text, Settings *out, std::vector<ParseIssue> *issues)
{
    if (!out) return Status::ParseError;
    std::istringstream in(text);
    std::string raw;
    int line = 0;
    bool bad = false;
    while (std::getline(in, raw)) {
        line++;
        std::size_t hash = raw.find('#');
        if (hash != std::string::npos) raw.erase(hash);
        std::string l = trim(raw);
        if (l.empty()) continue;
        std::size_t eq = l.find('=');
        if (eq == std::string::npos) { if (issues) issues->push_back({line, "missing '='"}); bad = true; continue; }
        std::string k = trim(l.substr(0, eq)), v = trim(l.substr(eq + 1));
        if (k == "poll_interval_ms") { if (!parse_int(v, &out->poll_interval_ms)) { if (issues) issues->push_back({line, "bad integer"}); bad = true; } }
        else if (k == "max_retries") { if (!parse_int(v, &out->max_retries)) { if (issues) issues->push_back({line, "bad integer"}); bad = true; } }
        else if (k == "scale") { char *e = nullptr; double d = std::strtod(v.c_str(), &e); if (v.empty() || *e) { if (issues) issues->push_back({line, "bad number"}); bad = true; } else out->scale = d; }
        else if (k == "verbose") { if (!parse_bool(v, &out->verbose)) { if (issues) issues->push_back({line, "bad boolean"}); bad = true; } }
        else if (k == "device_name") out->device_name = v;
        else if (kStrictKeys) { if (issues) issues->push_back({line, "unknown key"}); bad = true; }
    }
    return bad ? Status::ParseError : Status::Ok;
}

Status validate(const Settings &s)
{
    if (s.device_name.empty()) return Status::MissingRequired;
    if (s.poll_interval_ms < 10 || s.poll_interval_ms > 60000) return Status::OutOfRange;
    if (s.max_retries < 0 || s.max_retries > 10) return Status::OutOfRange;
    if (!(s.scale > 0.0)) return Status::OutOfRange;
    return Status::Ok;
}
}  // namespace cfg
