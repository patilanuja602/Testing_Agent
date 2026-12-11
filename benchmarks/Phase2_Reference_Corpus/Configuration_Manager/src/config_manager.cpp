#include "config_manager.hpp"
#include <fstream>
#include <sstream>

namespace cfg {

ConfigManager::~ConfigManager()
{
    if (initialised_ && dirty_) save();
}

Status ConfigManager::init(const std::string &path)
{
    if (initialised_) return Status::AlreadyInitialised;
    Settings loaded;
    std::ifstream f(path);
    if (f) {
        std::stringstream ss;
        ss << f.rdbuf();
        Status s = parse_text(ss.str(), &loaded, &issues_);
        if (s != Status::Ok) return s;
    }
    Status v = validate(loaded);
    if (v != Status::Ok) return v;
    settings_ = loaded;
    path_ = path;
    initialised_ = true;
    dirty_ = false;
    return Status::Ok;
}

Status ConfigManager::set_poll_interval(int ms)
{
    if (!initialised_) return Status::NotInitialised;
    if (ms < 10 || ms > 60000) return Status::OutOfRange;
    if (ms != settings_.poll_interval_ms) { settings_.poll_interval_ms = ms; dirty_ = true; }
    return Status::Ok;
}

Status ConfigManager::set_device_name(const std::string &n)
{
    if (!initialised_) return Status::NotInitialised;
    if (trim(n).empty()) return Status::MissingRequired;
    settings_.device_name = trim(n);
    dirty_ = true;
    return Status::Ok;
}

Status ConfigManager::save()
{
    if (!initialised_) return Status::NotInitialised;
    std::ofstream o(path_, std::ios::trunc);
    if (!o) return Status::IoError;
    o << "device_name = " << settings_.device_name << "\n"
      << "poll_interval_ms = " << settings_.poll_interval_ms << "\n"
      << "max_retries = " << settings_.max_retries << "\n"
      << "scale = " << settings_.scale << "\n"
      << "verbose = " << (settings_.verbose ? "true" : "false") << "\n";
    if (!o) return Status::IoError;
    dirty_ = false;
    return Status::Ok;
}

Status ConfigManager::shutdown()
{
    if (!initialised_) return Status::NotInitialised;
    Status s = Status::Ok;
    if (dirty_) s = save();
    initialised_ = false;
    return s;
}
}  // namespace cfg
