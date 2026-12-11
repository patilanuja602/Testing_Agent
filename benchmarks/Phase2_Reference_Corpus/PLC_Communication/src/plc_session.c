#include <string.h>
#include "plc_session.h"
#include "plc_frame.h"

#define CMD_HELLO 0x01
#define FAIL_LIMIT_LINK_DOWN 5

plc_err_t plc_init(plc_ctx_t *ctx, const plc_transport_t *io)
{
    if (ctx == 0 || io == 0 || io->send == 0 || io->recv == 0) return PLC_E_PARAM;
    memset(ctx, 0, sizeof(*ctx));
    ctx->io = *io;
    ctx->link = LINK_DOWN;
    ctx->last_rx_seq = -1;
    return PLC_OK;
}

static plc_err_t exchange_once(plc_ctx_t *ctx, const plc_msg_t *req, plc_msg_t *resp)
{
    uint8_t tx[PLC_MAX_PAYLOAD + 8];
    uint8_t rx[PLC_MAX_PAYLOAD + 8];
    size_t txlen = 0;
    int n;
    plc_err_t e = plc_frame_encode(req, tx, sizeof(tx), &txlen);
    if (e != PLC_OK) return e;
    if (ctx->io.send(tx, txlen) < 0) return PLC_E_FRAME;
    n = ctx->io.recv(rx, sizeof(rx), PLC_RESP_TIMEOUT_MS);
    if (n == 0) return PLC_E_TIMEOUT;
    if (n < 0) return PLC_E_FRAME;
    e = plc_frame_decode(rx, (size_t)n, resp);
    if (e != PLC_OK) return e;
    if (resp->seq != req->seq) return PLC_E_FRAME;
    return PLC_OK;
}

plc_err_t plc_connect(plc_ctx_t *ctx)
{
    plc_msg_t req, resp;
    plc_err_t e;
    if (ctx == 0) return PLC_E_PARAM;
    if (ctx->link == LINK_UP) return PLC_E_STATE;
    ctx->link = LINK_CONNECTING;
    memset(&req, 0, sizeof(req));
    req.seq = ctx->tx_seq;
    req.cmd = CMD_HELLO;
    e = exchange_once(ctx, &req, &resp);
    if (e != PLC_OK) { ctx->link = LINK_DOWN; return e; }
    ctx->tx_seq++;
    ctx->link = LINK_UP;
    ctx->consecutive_failures = 0;
    return PLC_OK;
}

void plc_disconnect(plc_ctx_t *ctx)
{
    if (ctx == 0) return;
    ctx->link = LINK_DOWN;
    ctx->last_rx_seq = -1;
}

plc_err_t plc_request(plc_ctx_t *ctx, uint8_t cmd, const uint8_t *data, uint8_t len, plc_msg_t *resp)
{
    plc_msg_t req;
    plc_err_t e = PLC_E_TIMEOUT;
    int attempt;
    if (ctx == 0 || resp == 0 || (len > 0 && data == 0)) return PLC_E_PARAM;
    if (len > PLC_MAX_PAYLOAD) return PLC_E_OVERFLOW;
    if (ctx->link != LINK_UP) return PLC_E_STATE;
    req.seq = ctx->tx_seq;
    req.cmd = cmd;
    req.len = len;
    if (len) memcpy(req.payload, data, len);
    for (attempt = 0; attempt <= PLC_MAX_RETRIES; attempt++) {
        e = exchange_once(ctx, &req, resp);
        if (e == PLC_OK) {
            if (ctx->last_rx_seq == (int16_t)resp->seq) return PLC_E_DUP;
            ctx->last_rx_seq = resp->seq;
            ctx->tx_seq++;
            ctx->consecutive_failures = 0;
            return PLC_OK;
        }
        ctx->stat_retries++;
    }
    if (ctx->consecutive_failures < 255) ctx->consecutive_failures++;
    if (ctx->consecutive_failures >= FAIL_LIMIT_LINK_DOWN) ctx->link = LINK_DOWN;
    return e;
}

plc_err_t plc_reconnect(plc_ctx_t *ctx)
{
    if (ctx == 0) return PLC_E_PARAM;
    plc_disconnect(ctx);
    return plc_connect(ctx);
}
