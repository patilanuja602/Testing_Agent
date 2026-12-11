#pragma once
#include <memory>
#include "config_parser.hpp"

namespace cfg {

class ConfigManager {
public:
    ~ConfigManager();
    Status init(const std::string &path);          // load from file; missing file => defaults but device_name required
    Status shutdown();                              // persists state and releases resources
    Status set_poll_interval(int ms);
    Status set_device_name(const std::string &n);
    const Settings &settings() const { return settings_; }
    bool initialised() const { return initialised_; }
    bool dirty() const { return dirty_; }
    Status save();
private:
    Settings settings_;
    std::string path_;
    bool initialised_ = false;
    bool dirty_ = false;
    std::vector<ParseIssue> issues_;
};
}  // namespace cfg
