# Saatva adjustable bed MCP

Bluetooth MCP server for a Saatva adjustable bed. Home Assistant, or any MCP client, can call the remote-style tools. The server also publishes a device schema that the [MCP Devices](https://github.com/armedad/ha-mcp-devices) integration uses to create Home Assistant entities.

## What it serves

The MCP endpoint is `http://<pc>:8952/mcp`. Requests need `Authorization: Bearer <token>`.

`device_schema` returns the devices and entities. The bed does not report position, so the head and feet covers use assumed state. Open starts raising, close starts lowering, and stop ends the move.

Short presses are `head_up`, `head_down`, `feet_up`, and `feet_down`. They move for `pulse_seconds` (0.4 by default) and then stop.

Continuous moves use `start_head_up`, `start_head_down`, `start_feet_up`, and `start_feet_down`. They keep repeating the Bluetooth command until `stop`, or until `max_move_seconds` (30 by default).

Other tools match the remote: `flat`, `zero_g`, `anti_snore`, `memory_1`, `memory_2`, `tv`, `light`, `massage`, `bed_status`, and `disconnect`.

`side` defaults to `both`. A split base has one Bluetooth receiver per side.

## Run

```bat
python -m pip install -r requirements.txt
copy bridge-config.example.json bridge-config.json
python bridge.py
```

Edit `bridge-config.json` with the receiver names and addresses from a Bluetooth scan, and set a token. The bed accepts one Bluetooth controller at a time. After 90 seconds of idle the server disconnects.

The Bluetooth addresses in the example are from one bed. Scan yours before relying on them.
