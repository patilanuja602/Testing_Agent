#include <gtest/gtest.h>
#include <cstdio>
#include <fstream>
#include "config_manager.hpp"
using namespace cfg;

static std::string tmpfile_with(const std::string &content) {
    std::string p = "/tmp/cfgtest_" + std::to_string(::testing::UnitTest::GetInstance()->random_seed()) + "_" + ::testing::UnitTest::GetInstance()->current_test_info()->name() + ".cfg";
    std::ofstream o(p); o << content; return p;
}

TEST(Parser, BoolWords) { bool b = true; EXPECT_TRUE(parse_bool("no", &b)); EXPECT_FALSE(b); EXPECT_FALSE(parse_bool("maybe", &b)); }
TEST(Parser, IntTrailingGarbage) { int x; EXPECT_FALSE(parse_int("12ab", &x)); EXPECT_TRUE(parse_int("-5", &x)); EXPECT_EQ(x, -5); }
TEST(Parser, CommentsAndBlank) { Settings s; std::vector<ParseIssue> is; EXPECT_EQ(parse_text("# c\n\ndevice_name = x # tail\n", &s, &is), Status::Ok); EXPECT_EQ(s.device_name, "x"); }
TEST(Parser, MissingEquals) { Settings s; std::vector<ParseIssue> is; EXPECT_EQ(parse_text("junk\n", &s, &is), Status::ParseError); ASSERT_EQ(is.size(), 1u); EXPECT_EQ(is[0].line, 1); }
TEST(Validate, Bounds) {
    Settings s; s.device_name = "d"; s.poll_interval_ms = 10; EXPECT_EQ(validate(s), Status::Ok);
    s.poll_interval_ms = 9; EXPECT_EQ(validate(s), Status::OutOfRange);
    s.poll_interval_ms = 60000; EXPECT_EQ(validate(s), Status::Ok); s.poll_interval_ms = 60001; EXPECT_EQ(validate(s), Status::OutOfRange);
    s.poll_interval_ms = 100; s.scale = 0.0; EXPECT_EQ(validate(s), Status::OutOfRange);
}
TEST(Validate, DeviceNameRequired) { Settings s; EXPECT_EQ(validate(s), Status::MissingRequired); }
TEST(Manager, InitTwice) { std::string p = tmpfile_with("device_name = d\n"); ConfigManager m; ASSERT_EQ(m.init(p), Status::Ok); EXPECT_EQ(m.init(p), Status::AlreadyInitialised); std::remove(p.c_str()); }
TEST(Manager, SetBeforeInit) { ConfigManager m; EXPECT_EQ(m.set_poll_interval(100), Status::NotInitialised); }
TEST(Manager, PollBoundsAndDirty) { std::string p = tmpfile_with("device_name = d\n"); ConfigManager m; m.init(p); EXPECT_EQ(m.set_poll_interval(60000), Status::Ok); EXPECT_EQ(m.set_poll_interval(60001), Status::OutOfRange); EXPECT_TRUE(m.dirty()); std::remove(p.c_str()); }
TEST(Manager, ShutdownPersists) {
    std::string p = tmpfile_with("device_name = d\n");
    { ConfigManager m; m.init(p); m.set_poll_interval(250); EXPECT_EQ(m.shutdown(), Status::Ok); EXPECT_FALSE(m.initialised()); }
    ConfigManager n; ASSERT_EQ(n.init(p), Status::Ok); EXPECT_EQ(n.settings().poll_interval_ms, 250); std::remove(p.c_str());
}
TEST(Manager, MissingFileFails) { ConfigManager m; EXPECT_EQ(m.init("/nonexistent/dir/x.cfg"), Status::MissingRequired); }
