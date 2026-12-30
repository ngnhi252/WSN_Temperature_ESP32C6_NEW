#ifndef WSN_TOPOLOGY_H
#define WSN_TOPOLOGY_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ID nut (byte node_id trong goi tin). Doi cay thi sua bang trong wsn_topology.c. */
#define WSN_ID_NONE   0xFF
#define WSN_ID_GW     0
#define WSN_ID_N1     1     // tang 2, Router (relay cho N1.1)
#define WSN_ID_N2     2     // tang 2, Router (relay cho N2.1)
#define WSN_ID_N      3     // tang 1, Router (relay cho N1, N2); la N3 cu
#define WSN_ID_N11    5     // tang 3, End Device (ID 4 danh cho N4 cu, de trong)
#define WSN_ID_N21    6     // tang 3, End Device

#define WSN_TOPO_MAX_NODES  8

/* Chu ky gui (s) cua moi nut. T1-T5: 5. T6: 3 (OFFLINE sau 14 s). T7: 30 roi 120. T8 va van hanh: 30.
 * Doi so nay thi build va nap lai TAT CA nut dang dung va gateway. */
#define WSN_PERIOD_S        5

/* Chu ky tu muc nay tro len thi End Device tu deep sleep giua hai lan gui; ngan hon thi luon thuc. */
#define WSN_SLEEP_MIN_PERIOD_S  30

/* Mot lan do vuot nguong (chua ALARM) thi do lai sau chung nay giay thay vi cho het chu ky. */
#define WSN_ALARM_RECHECK_S 5

typedef enum {
    WSN_ROLE_COORDINATOR = 0,
    WSN_ROLE_ROUTER,
    WSN_ROLE_END_DEVICE,
} wsn_role_t;

typedef struct {
    uint8_t     id;
    uint8_t     parent_id;      // WSN_ID_NONE neu la goc (GW)
    uint8_t     level;          // 0 = GW, 1.. = tang
    wsn_role_t  role;           // co con thi la Router, la thi End Device
    const char *name;
    float       temp_low_c;     // nguong canh bao duoi
    float       temp_high_c;    // nguong canh bao tren
    uint16_t    period_s;       // chu ky gui (s); GW bao OFFLINE sau 3 * period_s + 5 s
} wsn_node_info_t;

size_t wsn_topo_count(void);
const wsn_node_info_t *wsn_topo_at(size_t index);
const wsn_node_info_t *wsn_topo_get(uint8_t id);        // NULL neu khong co
int  wsn_topo_index(uint8_t id);                         // -1 neu khong co
const char *wsn_topo_name(uint8_t id);                   // "?" neu khong co
bool wsn_topo_has_children(uint8_t id);
bool wsn_topo_is_descendant(uint8_t ancestor, uint8_t id);   // id nam trong cay con cua ancestor (khong tinh chinh no)
uint8_t wsn_topo_next_hop_down(uint8_t self, uint8_t dst);   // con cua self dan toi dst; WSN_ID_NONE neu khong co

#ifdef __cplusplus
}
#endif

#endif // WSN_TOPOLOGY_H
