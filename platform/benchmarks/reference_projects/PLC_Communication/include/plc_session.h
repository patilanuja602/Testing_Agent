#ifndef PLC_SESSION_H
#define PLC_SESSION_H
#include "plc_types.h"
plc_err_t plc_init(plc_ctx_t *ctx, const plc_transport_t *io);
plc_err_t plc_connect(plc_ctx_t *ctx);
void plc_disconnect(plc_ctx_t *ctx);
plc_err_t plc_request(plc_ctx_t *ctx, uint8_t cmd, const uint8_t *data, uint8_t len, plc_msg_t *resp);
plc_err_t plc_reconnect(plc_ctx_t *ctx);
#endif
