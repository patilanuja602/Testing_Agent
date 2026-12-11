#pragma once
#include "config_types.hpp"

namespace cfg {
std::string trim(const std::string &s);
bool parse_bool(const std::string &v, bool *out);
bool parse_int(const std::string &v, int *out);
// Parses "key = value" lines; '#' starts a comment. Issues are appended for bad lines.
Status parse_text(const std::string &text, Settings *out, std::vector<ParseIssue> *issues);
Status validate(const Settings &s);
}  // namespace cfg
