#include <string.h>
#include "sensor_monitor.h"
#include "sensor_conv.h"

#define MAX_FAULTS_BEFORE_LATCH 3

static sensor_channel_t g_ch[SENSOR_MAX_CHANNELS];

void sensor_monitor_init(void)
{
    memset(g_ch, 0, sizeof(g_ch));
}

sns_status_t sensor_channel_setup(uint8_t ch, const sensor_cfg_t *cfg)
{
    if (cfg == 0) return SNS_ERR_NULL;
    if (ch >= SENSOR_MAX_CHANNELS) return SNS_ERR_CHANNEL;
    memset(&g_ch[ch], 0, sizeof(g_ch[ch]));
    g_ch[ch].cfg = *cfg;
    g_ch[ch].connected = 1;
    return SNS_OK;
}

static void push_sample(sensor_channel_t *c, float v)
{
    c->window[c->head] = v;
    c->head = (uint8_t)((c->head + 1) % SENSOR_FILTER_DEPTH);
    if (c->count < SENSOR_FILTER_DEPTH) c->count++;
    c->last_value = v;
}

static float window_avg(const sensor_channel_t *c)
{
    float sum = 0.0f;
    uint8_t i;
    if (c->count == 0) return 0.0f;
    for (i = 0; i < c->count; i++) sum += c->window[i];
    return sum / (float)c->count;
}

static void update_alarm(sensor_channel_t *c, float v)
{
    const sensor_cfg_t *k = &c->cfg;
    switch (c->alarm) {
    case ALM_HIGH:
        if (v < k->alarm_high - k->hysteresis) c->alarm = ALM_NONE;
        break;
    case ALM_LOW:
        if (v > k->alarm_low + k->hysteresis) c->alarm = ALM_NONE;
        break;
    case ALM_FAULT:
        break;
    default:
        if (v >= k->alarm_high) c->alarm = ALM_HIGH;
        else if (v <= k->alarm_low) c->alarm = ALM_LOW;
        break;
    }
}

sns_status_t sensor_submit(uint8_t ch, uint16_t raw, uint32_t now_ms)
{
    sensor_channel_t *c;
    float eng;
    sns_status_t st;
    if (ch >= SENSOR_MAX_CHANNELS) return SNS_ERR_CHANNEL;
    c = &g_ch[ch];
    if (!c->connected) return SNS_ERR_DISCONNECTED;
    st = sensor_convert(&c->cfg, raw, &eng);
    if (st != SNS_OK) {
        if (c->fault_count < 255) c->fault_count++;
        if (c->fault_count >= MAX_FAULTS_BEFORE_LATCH) c->alarm = ALM_FAULT;
        return st;
    }
    /* a good sample clears the fault counter and recovers a latched fault */
    c->fault_count = 0;
    if (c->alarm == ALM_FAULT) c->alarm = ALM_NONE;
    push_sample(c, eng);
    c->last_update_ms = now_ms;
    update_alarm(c, window_avg(c));
    return SNS_OK;
}

sns_status_t sensor_check_timeout(uint8_t ch, uint32_t now_ms)
{
    sensor_channel_t *c;
    if (ch >= SENSOR_MAX_CHANNELS) return SNS_ERR_CHANNEL;
    c = &g_ch[ch];
    if (!c->connected) return SNS_ERR_DISCONNECTED;
    if (c->count == 0) return SNS_OK;
    if ((uint32_t)(now_ms - c->last_update_ms) > SENSOR_TIMEOUT_MS) {
        c->alarm = ALM_FAULT;
        return SNS_ERR_TIMEOUT;
    }
    return SNS_OK;
}

void sensor_set_connected(uint8_t ch, uint8_t connected)
{
    if (ch >= SENSOR_MAX_CHANNELS) return;
    g_ch[ch].connected = connected ? 1 : 0;
    if (!connected) g_ch[ch].alarm = ALM_FAULT;
}

sns_status_t sensor_get_filtered(uint8_t ch, float *out)
{
    if (out == 0) return SNS_ERR_NULL;
    if (ch >= SENSOR_MAX_CHANNELS) return SNS_ERR_CHANNEL;
    if (g_ch[ch].count == 0) return SNS_ERR_TIMEOUT;
    *out = window_avg(&g_ch[ch]);
    return SNS_OK;
}

alarm_level_t sensor_get_alarm(uint8_t ch)
{
    if (ch >= SENSOR_MAX_CHANNELS) return ALM_FAULT;
    return g_ch[ch].alarm;
}

uint8_t sensor_fault_count(uint8_t ch)
{
    if (ch >= SENSOR_MAX_CHANNELS) return 0;
    return g_ch[ch].fault_count;
}
