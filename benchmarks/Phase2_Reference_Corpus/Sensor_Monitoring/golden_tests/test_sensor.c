#include "unity.h"
#include "sensor_conv.h"
#include "sensor_monitor.h"

static sensor_cfg_t cfg = {0, 1000, 0.0f, 100.0f, 10.0f, 90.0f, 5.0f};

void setUp(void) { sensor_monitor_init(); sensor_channel_setup(0, &cfg); }
void tearDown(void) {}

void test_convert_midpoint(void) { float o; TEST_ASSERT_EQUAL(SNS_OK, sensor_convert(&cfg, 500, &o)); TEST_ASSERT_FLOAT_WITHIN(0.01f, 50.0f, o); }
void test_convert_null_out(void) { TEST_ASSERT_EQUAL(SNS_ERR_NULL, sensor_convert(&cfg, 500, 0)); }
void test_raw_lower_bound(void) { TEST_ASSERT_EQUAL(1, sensor_raw_valid(&cfg, 0)); }
void test_raw_out_of_range(void) { float o; TEST_ASSERT_EQUAL(SNS_ERR_RANGE, sensor_convert(&cfg, 1001, &o)); }
void test_timeout_boundary(void) {
    sensor_submit(0, 500, 1000);
    TEST_ASSERT_EQUAL(SNS_OK, sensor_check_timeout(0, 1500));
    TEST_ASSERT_EQUAL(SNS_ERR_TIMEOUT, sensor_check_timeout(0, 1501));
}
void test_fault_latch_and_recovery(void) {
    sensor_submit(0, 5000, 1); sensor_submit(0, 5000, 2);
    TEST_ASSERT_EQUAL(ALM_NONE, sensor_get_alarm(0));
    sensor_submit(0, 5000, 3);
    TEST_ASSERT_EQUAL(ALM_FAULT, sensor_get_alarm(0));
    sensor_submit(0, 500, 4);
    TEST_ASSERT_EQUAL(ALM_NONE, sensor_get_alarm(0));
}
void test_disconnected_rejected(void) { sensor_set_connected(0, 0); TEST_ASSERT_EQUAL(SNS_ERR_DISCONNECTED, sensor_submit(0, 500, 1)); }
void test_filter_average_partial_window(void) {
    float o; sensor_submit(0, 200, 1); sensor_submit(0, 400, 2);
    TEST_ASSERT_EQUAL(SNS_OK, sensor_get_filtered(0, &o));
    TEST_ASSERT_FLOAT_WITHIN(0.01f, 30.0f, o);
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_convert_midpoint); RUN_TEST(test_convert_null_out); RUN_TEST(test_raw_lower_bound);
    RUN_TEST(test_raw_out_of_range); RUN_TEST(test_timeout_boundary); RUN_TEST(test_fault_latch_and_recovery);
    RUN_TEST(test_disconnected_rejected); RUN_TEST(test_filter_average_partial_window);
    return UNITY_END();
}
