# Heiman HA Bridge

> English | [中文文档](./README_zh.md)

A Home Assistant custom integration that syncs HA devices into the **Heiman Home / Smart Life Hub** App.

Built on a bidirectional MQTT thing-model channel: control your Home Assistant devices from the App, and see their live state synced back in real time.

## Features

### P0 · Bidirectional Control
- **MQTT persistent connection** (`mqtt_client.py`): threaded paho-mqtt client, TLS certificate verification, credentials issued by the cloud backend, automatic reconnect with re-subscription.
- **Downstream control**: subscribes to `thing/property/set` and `thing/action/execute`, maps them to HA service calls via `property_mapping`, and immediately replies with `property/report`.
- **Upstream state**: HA entity state changes are batched with a 2-second debounce and published to `thing/data/batch_report`.
- **Sub-device topology**: `device/list/found`, `topo/get`, `topo/add/notify`, `sub/delete`, `unbind/notice`.

### P1 · Experience & Resilience
- `QrCodeSelector` renders a real, scannable QR code image.
- `region_mapping.py` routes to regional endpoints by API Key prefix.
- `storage.py` persists gateway credentials in the HA Store and restores them on reload.
- `services.py` enforces a service allowlist and entity capability gating.
- `entity_filter.py` filters entities and resolves primary domain priority.
- OptionsFlow to rebind or remove the gateway.

### P2 · Thing-Model Mapping
- `property_mapping.py` provides declarative bidirectional DP↔HA mapping across 11+ domains:
  `light`, `switch`, `sensor`, `binary_sensor`, `climate`, `cover`, `fan`, `humidifier`, `vacuum`, `water_heater`, `media_player`, `camera`.

## MQTT Topic Protocol

All topics are prefixed with `ha/{gatewayId}/` and match the backend `HaMqttTopics` constants:

| Direction | Topic | Purpose |
|---|---|---|
| Downstream | `thing/property/set` | App control properties |
| Downstream | `thing/action/execute` | App action commands |
| Upstream | `thing/property/report` | Single-device state report / command acknowledgment |
| Upstream | `thing/data/batch_report` | Batched state reports |
| Upstream | `device/list/found` | Report discoverable HA devices |
| Bidirectional | `device/topo/get` / `_response` | Cloud topology as source of truth |
| Bidirectional | `device/topo/add/notify` / `_response` | Confirm adding sub-devices |
| Upstream | `device/sub/bind` / `sub/delete` | Sub-device bind / delete |
| Downstream | `device/unbind/notice` | Cloud unbind notification |

## Installation

### Option 1: HACS (Recommended)
1. Open HACS → Integrations → top-right menu → Custom repositories.
2. Add this repository URL and select category: **Integration**.
3. Search for `Heiman HA Bridge`, install it, and restart Home Assistant.

### Option 2: Manual installation
```bash
bash scripts/install_to_ha.sh /config
```
Or copy the entire `heiman_ha_bridge` folder into `config/custom_components/heiman_ha_bridge`, then restart Home Assistant.

## Configuration
1. Generate an API Key starting with `sk-` on the Heiman developer platform.
2. In HA: **Settings → Devices & services → Add integration** → search `Heiman HA Bridge`.
3. Paste the API Key and submit; the cloud creates a virtual gateway and generates a QR code.
4. Scan the displayed QR code in the App (**Third-party services → Connect HA Devices to the App → Scan to add**).
5. **Return to the HA page and click Submit after scanning**, otherwise the gateway will not activate.
6. Add sub-devices in the App's gateway details panel; bidirectional control is then active.

## Project Layout
```
heiman_ha_bridge/
├── __init__.py            # Integration entry, MQTT bidirectional coordinator
├── mqtt_client.py         # P0 MQTT client (threaded / TLS / reconnect & re-subscribe)
├── property_mapping.py    # P2 DP↔HA bidirectional property mapping
├── services.py            # P1 service allowlist & capability gating
├── entity_filter.py       # P1 entity filtering & primary domain priority
├── region_mapping.py      # P1 regional endpoint mapping
├── storage.py             # P1 HA Store credential persistence
├── api_client.py          # Cloud HTTPS API wrapper
├── config_flow.py         # Config flow (real QR + two-phase confirm + OptionsFlow)
├── const.py               # Constants & topic protocol
├── device.py              # Device mapping compatibility module
├── manifest.json          # cloud_push + paho-mqtt==2.1.0
├── strings.json           # English strings
├── translations/          # Localization (en / zh-Hans)
├── README.md              # English documentation (default)
├── README_zh.md           # Chinese documentation
├── hacs.json
└── scripts/install_to_ha.sh
```

## Requirements
- Home Assistant 2024.1+
- `paho-mqtt==2.1.0` (installed automatically from manifest), `aiohttp`, `voluptuous` (bundled with HA)
- Cloud backend must serve `/api-app/ha/*` and the MQTT bidirectional channel (see `ha-backend-delivery.md`)

## Notes
- The API Key is never persisted in HA config; it is only used to verify and create the gateway.
- The QR code expires after 5 minutes and is single-use.
- MQTT uses temporary credentials issued by the backend; uninstalling the integration disconnects and clears them.
- State report failures are logged only and never affect local Home Assistant operation.
