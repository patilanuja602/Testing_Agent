#ifndef PLC_FRAME_H
#define PLC_FRAME_H
#include "plc_types.h"
/* frame: SOF | seq | cmd | len | payload | crc_hi | crc_lo */
plc_err_t plc_frame_encode(const plc_msg_t *msg, uint8_t *out, size_t cap, size_t *out_len);
plc_err_t plc_frame_decode(const uint8_t *buf, size_t len, plc_msg_t *msg);
#endif
