# Use LocalMind on a phone

The phone shows the pages; your computer does the work. Both must be on the same Wi-Fi.

1. **Allow connections from the network.** In `.env`, set

   ```dotenv
   HOST=0.0.0.0
   ```

2. **Start LocalMind**, or restart it so that the setting applies.

   - Docker: `docker compose up -d` (`docker compose restart` does not read `.env` again)
   - Without Docker: start the backend and the frontend as described in the [README](../README.md#7-run-it-locally).
     Keep the backend on `127.0.0.1`. Only port 3000 is needed from outside.

3. **Find the address of the computer.**

   | System | Command |
   |---|---|
   | Windows | `ipconfig`, line "IPv4 Address" of the Wi-Fi adapter |
   | macOS | `ipconfig getifaddr en0` |
   | Linux | `hostname -I` |

4. **Open it on the phone**, for example `http://192.168.1.100:3000`, and sign in.

Create the administrator account on the computer **before** step 1. Until it exists, the first visitor can create it.

## It does not open

- Are both on the same Wi-Fi? Guest networks often separate devices from each other.
- The firewall must allow incoming connections on TCP port 3000, for **private** networks only. Windows asks at the
  first start. To add the rule yourself, run PowerShell as administrator:

  ```powershell
  New-NetFirewallRule -DisplayName "LocalMind" -Direction Inbound -Protocol TCP -LocalPort 3000 -Profile Private -Action Allow
  ```

- Does `http://localhost:3000` work on the computer itself? If not, the problem is not the phone.
- Some routers change the computer's address. Look it up again.

## Good to know

- The computer must stay switched on and awake.
- The model runs on the computer, not on the phone. An answer takes as long as it does there.
- This does not make LocalMind reachable from the internet. Do not forward the port in your router.
- The connection is not encrypted (HTTP). Others on the same Wi-Fi could read the traffic, passwords included. Use it
  only in a network you trust, and set `HOST` back to `127.0.0.1` when you no longer need it. **Then
  repeat step 2**, because the port stays open until LocalMind has been started again.

## What was tested

All pages were tested in an emulated phone browser at 390 and 360 pixels: upload, ask, read a source, share, with
no sideways scrolling. On 2026-12-21 the same was done on an iPhone 16 Pro Max with Chrome, on the same Wi-Fi as a Windows computer
without Docker. Android phones have not been tested.
