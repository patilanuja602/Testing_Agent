#ifndef PLC_CRC_H
#define PLC_CRC_H
#include <stdint.h>
#include <stddef.h>
uint16_t plc_crc16(const uint8_t *data, size_t len);
#endif
