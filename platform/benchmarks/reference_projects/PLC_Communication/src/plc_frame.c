#include <string.h>
#include "plc_frame.h"
#include "plc_crc.h"

#define HDR_LEN 4
#define CRC_LEN 2

plc_err_t plc_frame_encode(const plc_msg_t *msg, uint8_t *out, size_t cap, size_t *out_len)
{
    size_t total;
    uint16_t crc;
    if (msg == 0 || out == 0 || out_len == 0) return PLC_E_PARAM;
    if (msg->len > PLC_MAX_PAYLOAD) return PLC_E_OVERFLOW;
    total = HDR_LEN + msg->len + CRC_LEN;
    if (cap < total) return PLC_E_OVERFLOW;
    out[0] = PLC_FRAME_SOF;
    out[1] = msg->seq;
    out[2] = msg->cmd;
    out[3] = msg->len;
    memcpy(&out[HDR_LEN], msg->payload, msg->len);
    crc = plc_crc16(&out[1], (size_t)(HDR_LEN - 1 + msg->len));
    out[HDR_LEN + msg->len] = (uint8_t)(crc >> 8);
    out[HDR_LEN + msg->len + 1] = (uint8_t)(crc & 0xFF);
    *out_len = total;
    return PLC_OK;
}

plc_err_t plc_frame_decode(const uint8_t *buf, size_t len, plc_msg_t *msg)
{
    uint16_t rx_crc, calc;
    uint8_t plen;
    if (buf == 0 || msg == 0) return PLC_E_PARAM;
    if (len < HDR_LEN + CRC_LEN) return PLC_E_FRAME;
    if (buf[0] != PLC_FRAME_SOF) return PLC_E_FRAME;
    plen = buf[3];
    if (plen > PLC_MAX_PAYLOAD) return PLC_E_OVERFLOW;
    if (len != (size_t)(HDR_LEN + plen + CRC_LEN)) return PLC_E_FRAME;
    rx_crc = (uint16_t)(((uint16_t)buf[HDR_LEN + plen] << 8) | buf[HDR_LEN + plen + 1]);
    calc = plc_crc16(&buf[1], (size_t)(HDR_LEN - 1 + plen));
    if (rx_crc != calc) return PLC_E_CRC;
    msg->seq = buf[1];
    msg->cmd = buf[2];
    msg->len = plen;
    memcpy(msg->payload, &buf[HDR_LEN], plen);
    return PLC_OK;
}
