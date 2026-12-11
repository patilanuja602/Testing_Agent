#include <string.h>
#include "unity.h"
#include "plc_crc.h"
#include "plc_frame.h"
#include "plc_session.h"

static uint8_t last_tx[64]; static size_t last_tx_len;
static int recv_mode; /* 0 echo-valid, 1 timeout, 2 fixed-seq reply, 3 corrupt */
static int fixed_seq; static int send_calls;

static int stub_send(const uint8_t *b, size_t n) { memcpy(last_tx, b, n); last_tx_len = n; send_calls++; return (int)n; }
static int stub_recv(uint8_t *b, size_t cap, uint32_t t) {
    plc_msg_t m; size_t n = 0; (void)t; (void)cap;
    if (recv_mode == 1) return 0;
    memset(&m, 0, sizeof m); m.seq = (recv_mode == 2) ? (uint8_t)fixed_seq : last_tx[1]; m.cmd = 0x80;
    plc_frame_encode(&m, b, 64, &n);
    if (recv_mode == 3) b[n - 1] ^= 0xFF;
    return (int)n;
}
static plc_ctx_t ctx; static plc_transport_t io = {stub_send, stub_recv};

void setUp(void) { recv_mode = 0; send_calls = 0; plc_init(&ctx, &io); }
void tearDown(void) {}

void test_crc_known_vector(void) { TEST_ASSERT_EQUAL_HEX16(0x29B1, plc_crc16((const uint8_t *)"123456789", 9)); }
void test_encode_decode_roundtrip(void) {
    plc_msg_t a = {5, 9, 3, {1, 2, 3}}, b; uint8_t buf[64]; size_t n;
    TEST_ASSERT_EQUAL(PLC_OK, plc_frame_encode(&a, buf, sizeof buf, &n));
    TEST_ASSERT_EQUAL(9, n);
    TEST_ASSERT_EQUAL(PLC_OK, plc_frame_decode(buf, n, &b));
    TEST_ASSERT_EQUAL(3, b.len); TEST_ASSERT_EQUAL(5, b.seq);
}
void test_encode_rejects_oversize(void) { plc_msg_t a; uint8_t buf[64]; size_t n; memset(&a, 0, sizeof a); a.len = 33; TEST_ASSERT_EQUAL(PLC_E_OVERFLOW, plc_frame_encode(&a, buf, sizeof buf, &n)); }
void test_decode_bad_crc(void) { plc_msg_t a = {1, 2, 0, {0}}, b; uint8_t buf[64]; size_t n; plc_frame_encode(&a, buf, sizeof buf, &n); buf[n - 1] ^= 1; TEST_ASSERT_EQUAL(PLC_E_CRC, plc_frame_decode(buf, n, &b)); }
void test_decode_trailing_bytes_rejected(void) { plc_msg_t a = {1, 2, 0, {0}}, b; uint8_t buf[64]; size_t n; plc_frame_encode(&a, buf, sizeof buf, &n); buf[n] = 0; TEST_ASSERT_EQUAL(PLC_E_FRAME, plc_frame_decode(buf, n + 1, &b)); }
void test_connect_twice_rejected(void) { TEST_ASSERT_EQUAL(PLC_OK, plc_connect(&ctx)); TEST_ASSERT_EQUAL(PLC_E_STATE, plc_connect(&ctx)); }
void test_request_requires_link(void) { plc_msg_t r; TEST_ASSERT_EQUAL(PLC_E_STATE, plc_request(&ctx, 2, 0, 0, &r)); }
void test_retry_attempt_count(void) { plc_msg_t r; plc_connect(&ctx); send_calls = 0; recv_mode = 1; TEST_ASSERT_EQUAL(PLC_E_TIMEOUT, plc_request(&ctx, 2, 0, 0, &r)); TEST_ASSERT_EQUAL(4, send_calls); }
void test_duplicate_response(void) {
    plc_msg_t r; plc_connect(&ctx); recv_mode = 2; fixed_seq = 1;
    TEST_ASSERT_EQUAL(PLC_OK, plc_request(&ctx, 2, 0, 0, &r));
    ctx.tx_seq = 1; fixed_seq = 1;
    TEST_ASSERT_EQUAL(PLC_E_DUP, plc_request(&ctx, 2, 0, 0, &r));
}
void test_link_drops_after_five_failures(void) {
    plc_msg_t r; int i; plc_connect(&ctx); recv_mode = 1;
    for (i = 0; i < 4; i++) plc_request(&ctx, 2, 0, 0, &r);
    TEST_ASSERT_EQUAL(LINK_UP, ctx.link);
    plc_request(&ctx, 2, 0, 0, &r);
    TEST_ASSERT_EQUAL(LINK_DOWN, ctx.link);
    recv_mode = 0; TEST_ASSERT_EQUAL(PLC_OK, plc_reconnect(&ctx)); TEST_ASSERT_EQUAL(LINK_UP, ctx.link);
}

int main(void) {
    UNITY_BEGIN();
    RUN_TEST(test_crc_known_vector); RUN_TEST(test_encode_decode_roundtrip); RUN_TEST(test_encode_rejects_oversize);
    RUN_TEST(test_decode_bad_crc); RUN_TEST(test_decode_trailing_bytes_rejected); RUN_TEST(test_connect_twice_rejected);
    RUN_TEST(test_request_requires_link); RUN_TEST(test_retry_attempt_count); RUN_TEST(test_duplicate_response);
    RUN_TEST(test_link_drops_after_five_failures);
    return UNITY_END();
}
