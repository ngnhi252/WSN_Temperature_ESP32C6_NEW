#include "wsn_protocol.h"

void wsn_pkt_make(wsn_pkt_t *p, uint8_t node_id, uint16_t seq, uint32_t ts_ms, uint16_t vbat_mv,
                  uint8_t sensor_err, float temp_c, bool alarm_active)
{
    p->node_id = node_id;
    p->seq = seq;
    p->ts = ts_ms;
    p->vbat_mv = vbat_mv;

    if (sensor_err != WSN_SENSOR_ERR_NONE) {
        p->temp_c_x100 = 0;    // khong phai so do
        p->flags = (uint8_t)(WSN_FLAG_SENSOR_ERR | ((sensor_err & 0x07) << WSN_SENSOR_ERR_SHIFT));
    } else {
        p->temp_c_x100 = (int16_t)(temp_c * 100.0f);
        p->flags = 0x00;
    }
    if (alarm_active) {
        p->flags |= WSN_FLAG_ALARM;
    }
}
