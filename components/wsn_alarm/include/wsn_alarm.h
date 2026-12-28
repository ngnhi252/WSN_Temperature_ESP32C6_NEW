#ifndef WSN_ALARM_H
#define WSN_ALARM_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define WSN_ALARM_CONFIRM_COUNT  2   // so lan do lien tiep ngoai nguong moi bat ALARM

/* Canh bao nguong co hysteresis: bat khi WSN_ALARM_CONFIRM_COUNT lan do lien tiep ngoai [low, high],
 * chi tat khi vao lai [low + hyst, high - hyst]. */
typedef struct {
    float   low;
    float   high;
    float   hyst;
    uint8_t exceed_count;   // so lan do lien tiep ngoai nguong khi chua ALARM
    bool    active;
} wsn_alarm_t;

void wsn_alarm_init(wsn_alarm_t *a, float low, float high, float hyst);
bool wsn_alarm_update(wsn_alarm_t *a, float temp_c);   // tra ve trang thai canh bao sau khi cap nhat

#ifdef __cplusplus
}
#endif

#endif // WSN_ALARM_H
