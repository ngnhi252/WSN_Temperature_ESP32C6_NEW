#include "wsn_zb.h"
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_log.h"
#include "esp_err.h"
#include "nvs_flash.h"
#include "esp_zigbee_core.h"
#include "aps/esp_zigbee_aps.h"
#include "esp_ieee802154.h"
#include "sdkconfig.h"

static const char *TAG = "WSN_ZB";

#define PERMIT_JOIN_PERIOD_S    180
#define PERMIT_JOIN_REOPEN_MS   150000
#define TX_QUEUE_LEN            16      // Day thi wsn_zb_post() tra ve false
/* Router cho mot chut truoc khi chuyen tiep: log 30/12 cho thay goi vua nhan ma chuyen tiep ngay thi
 * phan lon den tre dung ~3 s. Thu 50 ms, neu con tre thi tang len 100 ms. Gateway khong cho. */
#define RELAY_TX_DELAY_MS       50

#if CONFIG_ZB_ZED
#define WSN_BUILD_IS_END_DEVICE 1
#else
#define WSN_BUILD_IS_END_DEVICE 0
#endif

typedef struct {
    uint16_t dst_short;
    uint8_t  cmd;
    uint8_t  len;
    uint8_t  data[sizeof(wsn_pkt_t)];
} tx_item_t;

static wsn_zb_config_t s_cfg;
static volatile bool s_joined = false;
static QueueHandle_t s_tx_queue;
static uint16_t s_ind_src = 0xFFFF;     // nguon va LQI cua frame APS gan nhat (chi dung trong task stack)
static uint8_t  s_ind_lqi;

/* Mang hop le: Router/ED khong the co dia chi 0x0000 (Coordinator) hay 0xFFFF/0xFFFE; Coordinator phai la 0x0000.
 * Goi trong ngu canh stack (signal handler) hoac trong esp_zb_lock. */
static bool network_is_valid(void)
{
    uint16_t sa = esp_zb_get_short_address();
    uint16_t pan = esp_zb_get_pan_id();
    if (pan == 0xFFFF) {
        return false;
    }
    if (s_cfg.role == WSN_ROLE_COORDINATOR) {
        return sa == WSN_COORDINATOR_SHORT_ADDR;
    }
    return (sa != 0xFFFF && sa != 0xFFFE && sa != WSN_COORDINATOR_SHORT_ADDR);
}

bool wsn_zb_is_joined(void)
{
    if (!s_joined) {
        return false;
    }
    esp_zb_lock_acquire(portMAX_DELAY);
    bool ok = network_is_valid();
    esp_zb_lock_release();
    return ok;
}

uint16_t wsn_zb_short_addr(void)
{
    esp_zb_lock_acquire(portMAX_DELAY);
    uint16_t sa = esp_zb_get_short_address();
    esp_zb_lock_release();
    return sa;
}

uint8_t wsn_zb_send(uint16_t dst_short, uint8_t cmd, const void *data, uint8_t len)
{
    esp_zb_zcl_custom_cluster_cmd_req_t req = {
        .zcl_basic_cmd = {
            .dst_addr_u.addr_short = dst_short,
            .dst_endpoint = WSN_ENDPOINT_ID,
            .src_endpoint = WSN_ENDPOINT_ID,
        },
        .address_mode = ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT,
        .profile_id = ESP_ZB_AF_HA_PROFILE_ID,
        .cluster_id = WSN_CUSTOM_CLUSTER_ID,
        .direction = ESP_ZB_ZCL_CMD_DIRECTION_TO_SRV,
        .custom_cmd_id = cmd,
        .data = {
            .type = ESP_ZB_ZCL_ATTR_TYPE_SET,
            .size = len,
            .value = (void *)data,
        },
    };

    esp_zb_lock_acquire(portMAX_DELAY);
    uint8_t tsn = esp_zb_zcl_custom_cluster_cmd_req(&req);
    esp_zb_lock_release();
    return tsn;
}

bool wsn_zb_post(uint16_t dst_short, uint8_t cmd, const void *data, uint8_t len)
{
    tx_item_t item = { .dst_short = dst_short, .cmd = cmd, .len = len };
    if (s_tx_queue == NULL || len > sizeof(item.data)) {
        return false;
    }
    memcpy(item.data, data, len);
    return xQueueSend(s_tx_queue, &item, 0) == pdTRUE;
}

/* Task gui chung: lay ban tin tu hang doi va gui ngoai callback cua stack */
static void tx_task(void *pvParameters)
{
    (void)pvParameters;
    tx_item_t item;
    while (1) {
        if (xQueueReceive(s_tx_queue, &item, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        if (s_cfg.role == WSN_ROLE_ROUTER) {
            vTaskDelay(pdMS_TO_TICKS(RELAY_TX_DELAY_MS));   /* khong giu lock Zigbee khi cho */
        }
        if (!wsn_zb_is_joined()) {
            ESP_LOGW(TAG, "TX_DROP | cmd=%u toi 0x%04hx, chua o trong mang", item.cmd, item.dst_short);
            continue;
        }
        wsn_zb_send(item.dst_short, item.cmd, item.data, item.len);
    }
}

/* ---------------- Nhan goi ---------------- */
/* APS indication den truoc callback ZCL cua cung frame: chi ghi lai LQI, tra ve false de stack xu ly tiep */
static bool aps_indication_cb(esp_zb_apsde_data_ind_t ind)
{
    if (ind.cluster_id == WSN_CUSTOM_CLUSTER_ID) {
        s_ind_src = ind.src_short_addr;
        s_ind_lqi = (ind.lqi < 0) ? 0 : (ind.lqi > 255) ? 255 : (uint8_t)ind.lqi;
    }
    return false;
}

static esp_err_t handle_custom_cmd(const esp_zb_zcl_custom_cluster_command_message_t *msg)
{
    if (msg == NULL || msg->info.status != ESP_ZB_ZCL_STATUS_SUCCESS) {
        return ESP_ERR_INVALID_ARG;
    }
    if (msg->info.dst_endpoint != WSN_ENDPOINT_ID || msg->info.cluster != WSN_CUSTOM_CLUSTER_ID) {
        return ESP_OK;      // khong phai cluster cua WSN
    }
    uint8_t cmd = msg->info.command.id;
    size_t need = (cmd == WSN_CMD_DATA) ? sizeof(wsn_pkt_t) : (cmd == WSN_CMD_ACK) ? sizeof(wsn_ack_t) : 0;
    if (need == 0 || msg->data.value == NULL || msg->data.size < need) {
        ESP_LOGW(TAG, "REJECT | cmd=%u, payload %u byte (can %u)",
                 cmd, (unsigned)msg->data.size, (unsigned)need);
        return ESP_ERR_INVALID_SIZE;
    }
    if (s_cfg.on_rx != NULL) {
        uint16_t src = msg->info.src_address.u.short_addr;
        wsn_zb_rx_t rx = { .cmd = cmd, .src_short = src, .rssi = msg->info.header.rssi,
                           .lqi = (s_ind_src == src) ? s_ind_lqi : 0 };
        s_ind_src = 0xFFFF;
        memcpy(&rx.pkt, msg->data.value, need);
        s_cfg.on_rx(&rx);
    }
    return ESP_OK;
}

static esp_err_t zb_action_handler(esp_zb_core_action_callback_id_t callback_id, const void *message)
{
    switch (callback_id) {
    case ESP_ZB_CORE_CMD_CUSTOM_CLUSTER_REQ_CB_ID:
        return handle_custom_cmd((const esp_zb_zcl_custom_cluster_command_message_t *)message);
    default:
        return ESP_OK;
    }
}

/* ---------------- Gia nhap mang ---------------- */
static void commissioning_cb(uint8_t mode_mask)
{
    ESP_ERROR_CHECK(esp_zb_bdb_start_top_level_commissioning(mode_mask));
}

/* Router/Coordinator: mo cua so permit-join de nut con gia nhap qua nut nay, tu mo lai dinh ky */
static void open_join_window_cb(uint8_t unused)
{
    (void)unused;
    esp_zb_bdb_open_network(PERMIT_JOIN_PERIOD_S);
    esp_zb_scheduler_alarm((esp_zb_callback_t)open_join_window_cb, 0, PERMIT_JOIN_REOPEN_MS);
}

static void on_network_ready(const char *why)
{
    s_joined = true;
    ESP_LOGI(TAG, "%s. PAN ID: 0x%04hx, Short Addr: 0x%04hx", why, esp_zb_get_pan_id(), esp_zb_get_short_address());
    ESP_LOGI(TAG, "Cong suat phat: %d dBm, kenh %d", esp_ieee802154_get_txpower(), WSN_ZIGBEE_CHANNEL);
    if (s_cfg.role != WSN_ROLE_END_DEVICE) {
        open_join_window_cb(0);
    }
}

void esp_zb_app_signal_handler(esp_zb_app_signal_t *signal_struct)
{
    uint32_t *p_sg_p = signal_struct->p_app_signal;
    esp_err_t err_status = signal_struct->esp_err_status;
    esp_zb_app_signal_type_t sig_type = *p_sg_p;
    bool is_coord = (s_cfg.role == WSN_ROLE_COORDINATOR);

    switch (sig_type) {
    case ESP_ZB_ZDO_SIGNAL_SKIP_STARTUP:
        ESP_LOGI(TAG, "Khoi tao Zigbee stack thanh cong");
        esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_INITIALIZATION);
        break;

    case ESP_ZB_BDB_SIGNAL_DEVICE_FIRST_START:
    case ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT:
        if (err_status == ESP_OK) {
            if (esp_zb_bdb_is_factory_new()) {
                if (is_coord) {
                    ESP_LOGI(TAG, "Lap mang moi tren kenh %d...", WSN_ZIGBEE_CHANNEL);
                    esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_NETWORK_FORMATION);
                } else {
                    ESP_LOGI(TAG, "Thiet bi moi, tim mang Zigbee tren kenh %d...", WSN_ZIGBEE_CHANNEL);
                    esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_NETWORK_STEERING);
                }
            } else if (network_is_valid()) {
                on_network_ready("Khoi dong lai, da co mang");
            } else {
                /* Du lieu mang trong NVS khong hop le (vi du short addr = 0x0000 cua Coordinator cu) */
                s_joined = false;
                ESP_LOGE(TAG, "Du lieu mang luu khong hop le (short=0x%04hx, PAN=0x%04hx): xoa va quet lai",
                         esp_zb_get_short_address(), esp_zb_get_pan_id());
                esp_zb_factory_reset();
            }
        } else {
            esp_zb_scheduler_alarm((esp_zb_callback_t)commissioning_cb, ESP_ZB_BDB_MODE_INITIALIZATION, 1000);
        }
        break;

    case ESP_ZB_BDB_SIGNAL_FORMATION:      // chi Coordinator
        if (err_status == ESP_OK) {
            on_network_ready("Da tao mang thanh cong");
        } else {
            esp_zb_scheduler_alarm((esp_zb_callback_t)commissioning_cb, ESP_ZB_BDB_MODE_NETWORK_FORMATION, 1000);
        }
        break;

    case ESP_ZB_BDB_SIGNAL_STEERING:       // Router / End Device
        if (err_status == ESP_OK) {
            on_network_ready("Da gia nhap mang");
        } else {
            s_joined = false;
            ESP_LOGW(TAG, "Chua thay mang, quet lai sau 2 s...");
            esp_zb_scheduler_alarm((esp_zb_callback_t)commissioning_cb, ESP_ZB_BDB_MODE_NETWORK_STEERING, 2000);
        }
        break;

    case ESP_ZB_ZDO_SIGNAL_LEAVE:
        if (!is_coord) {
            s_joined = false;
            ESP_LOGW(TAG, "Roi mang, quet lai...");
            esp_zb_scheduler_alarm((esp_zb_callback_t)commissioning_cb, ESP_ZB_BDB_MODE_NETWORK_STEERING, 1000);
        }
        break;

    default:
        break;
    }
}

/* ---------------- Task Zigbee ---------------- */
static void zb_task(void *pvParameters)
{
    (void)pvParameters;
    wsn_role_t role = s_cfg.role;

    esp_zb_cfg_t zb_cfg = {0};
    zb_cfg.install_code_policy = false;
    if (role == WSN_ROLE_END_DEVICE) {
        zb_cfg.esp_zb_role = ESP_ZB_DEVICE_TYPE_ED;
        zb_cfg.nwk_cfg.zed_cfg.ed_timeout = ESP_ZB_ED_AGING_TIMEOUT_64MIN;
        zb_cfg.nwk_cfg.zed_cfg.keep_alive = 3000;
    } else {
        zb_cfg.esp_zb_role = (role == WSN_ROLE_COORDINATOR) ? ESP_ZB_DEVICE_TYPE_COORDINATOR : ESP_ZB_DEVICE_TYPE_ROUTER;
        zb_cfg.nwk_cfg.zczr_cfg.max_children = 10;
    }
    esp_zb_init(&zb_cfg);
    if (role == WSN_ROLE_END_DEVICE) {
        /* rx-on-when-idle: nut cha gui APP_ACK thang toi ED, khong phai cho ED poll */
        esp_zb_set_rx_on_when_idle(true);
    }

    esp_zb_cluster_list_t *cluster_list = esp_zb_zcl_cluster_list_create();
    esp_zb_attribute_list_t *basic_cluster = esp_zb_basic_cluster_create(NULL);
    esp_zb_cluster_list_add_basic_cluster(cluster_list, basic_cluster, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    /* CLIENT: de gui ban tin. SERVER: de nhan ban tin (neu thieu server role, stack bo qua lenh gui toi nut nay).
     * End Device cung can SERVER de nhan APP_ACK tu nut cha. */
    esp_zb_attribute_list_t *custom_client = esp_zb_zcl_attr_list_create(WSN_CUSTOM_CLUSTER_ID);
    esp_zb_cluster_list_add_custom_cluster(cluster_list, custom_client, ESP_ZB_ZCL_CLUSTER_CLIENT_ROLE);
    esp_zb_attribute_list_t *custom_server = esp_zb_zcl_attr_list_create(WSN_CUSTOM_CLUSTER_ID);
    esp_zb_cluster_list_add_custom_cluster(cluster_list, custom_server, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE);

    esp_zb_ep_list_t *ep_list = esp_zb_ep_list_create();
    esp_zb_endpoint_config_t ep_cfg = {
        .endpoint = WSN_ENDPOINT_ID,
        .app_profile_id = ESP_ZB_AF_HA_PROFILE_ID,
        .app_device_id = (role == WSN_ROLE_END_DEVICE) ? ESP_ZB_HA_TEMPERATURE_SENSOR_DEVICE_ID
                       : (role == WSN_ROLE_ROUTER)     ? ESP_ZB_HA_RANGE_EXTENDER_DEVICE_ID
                                                       : ESP_ZB_HA_COMBINED_INTERFACE_DEVICE_ID,
        .app_device_version = 0,
    };
    esp_zb_ep_list_add_ep(ep_list, cluster_list, ep_cfg);

    esp_zb_device_register(ep_list);
    esp_zb_core_action_handler_register(zb_action_handler);
    esp_zb_aps_data_indication_handler_register(aps_indication_cb);
    esp_zb_set_primary_network_channel_set(1 << WSN_ZIGBEE_CHANNEL);

    ESP_ERROR_CHECK(esp_zb_start(false));
    esp_zb_stack_main_loop();
}

void wsn_zb_start(const wsn_zb_config_t *cfg)
{
    s_cfg = *cfg;

    /* Vai tro trong code phai khop voi thu vien Zigbee duoc build (Kconfig CONFIG_ZB_ZED / CONFIG_ZB_ZCZR) */
    if ((s_cfg.role == WSN_ROLE_END_DEVICE) != (WSN_BUILD_IS_END_DEVICE != 0)) {
        ESP_LOGE(TAG, "Sai cau hinh build: vai tro nut va CONFIG_ZB_ZED/CONFIG_ZB_ZCZR khong khop "
                      "(dung cfg/role_ed.defaults cho End Device, cfg/role_router.defaults cho Router)");
        abort();
    }

    ESP_ERROR_CHECK(nvs_flash_init());
    esp_zb_platform_config_t config = {
        .radio_config = {
            .radio_mode = ZB_RADIO_MODE_NATIVE,
        },
        .host_config = {
            .host_connection_mode = ZB_HOST_CONNECTION_MODE_NONE,
        },
    };
    ESP_ERROR_CHECK(esp_zb_platform_config(&config));

    s_tx_queue = xQueueCreate(TX_QUEUE_LEN, sizeof(tx_item_t));
    if (s_tx_queue == NULL) {
        ESP_LOGE(TAG, "Khong tao duoc hang doi gui");
        abort();
    }
    xTaskCreate(zb_task, "wsn_zb", 4096, NULL, 5, NULL);
    xTaskCreate(tx_task, "wsn_zb_tx", 4096, NULL, 4, NULL);
}
