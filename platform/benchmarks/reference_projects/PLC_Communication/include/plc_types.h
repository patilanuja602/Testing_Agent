#ifndef PLC_TYPES_H
#define PLC_TYPES_H
#include <stdint.h>
#include <stddef.h>

#define PLC_MAX_PAYLOAD   32
#define PLC_FRAME_SOF     0x7E
#define PLC_MAX_RETRIES   3
#define PLC_RESP_TIMEOUT_MS 200u

typedef enum { PLC_OK = 0, PLC_E_PARAM = -1, PLC_E_CRC = -2, PLC_E_FRAME = -3,
               PLC_E_TIMEOUT = -4, PLC_E_DUP = -5, PLC_E_STATE = -6, PLC_E_OVERFLOW = -7 } plc_err_t;
typedef enum { LINK_DOWN = 0, LINK_CONNECTING, LINK_UP } link_state_t;

typedef struct {
    uint8_t seq;
    uint8_t cmd;
    uint8_t len;
    uint8_t payload[PLC_MAX_PAYLOAD];
} plc_msg_t;

/* transport hooks supplied by the platform */
typedef struct {
    int (*send)(const uint8_t *buf, size_t len);
    int (*recv)(uint8_t *buf, size_t cap, uint32_t timeout_ms); /* bytes read, 0 on timeout, <0 on error */
} plc_transport_t;

typedef struct {
    plc_transport_t io;
    link_state_t link;
    uint8_t tx_seq;
    int16_t last_rx_seq;     /* -1 if none */
    uint8_t consecutive_failures;
    uint32_t stat_retries;
} plc_ctx_t;
#endif
