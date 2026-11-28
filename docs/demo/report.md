# Network discovery report

Scanned 2026-01-15T10:00:00+00:00 to 2026-01-15T10:02:21+00:00

## Networks

| Subnet | Found via | Hosts up |
|---|---|---|
| 192.168.10.0/24 | box:100.64.0.10:5555, tailscale:tvbox-hq | 8 |
| 10.20.0.0/24 | tailscale:tvbox-branch | 4 |

## Summary

- **File share (SMB)**: 4
- **SSH**: 3
- **Windows PC**: 3
- **CCTV/DVR**: 2
- **FTP server**: 2
- **Router/Gateway**: 2
- **Android (ADB)**: 1
- **NAS**: 1
- **Printer**: 1
- **Unknown**: 1

## 192.168.10.0/24

| IP | Type | Name | MAC | Open ports | Identified as |
|---|---|---|---|---|---|
| 192.168.10.1 | Router/Gateway | gateway | 02:00:00:0a:00:01 | 53/DNS, 80/HTTP, 443/HTTPS | lighttpd / Office Router |
| 192.168.10.20 | NAS, File share (SMB), FTP server, SSH | nas01 | 02:00:00:0a:00:14 | 21/FTP, 22/SSH, 445/SMB, 5000/Synology/UPnP, 5001/Synology-HTTPS | 220 Synology FTP server ready; nginx / Synology DiskStation |
| 192.168.10.25 | Printer | printer-hall | 02:00:00:0a:00:19 | 80/HTTP, 515/LPD, 631/IPP, 9100/JetDirect | HP HTTP Server / HP LaserJet MFP |
| 192.168.10.30 | CCTV/DVR | nvr | 02:00:00:0a:00:1e | 80/HTTP, 554/RTSP, 8000/HTTP-8000, 37777/Dahua | App-webs/ / NVR Login |
| 192.168.10.44 | Windows PC, File share (SMB) | acct-pc | 02:00:00:0a:00:2c | 135/MS-RPC, 139/NetBIOS, 445/SMB, 3389/RDP | - |
| 192.168.10.45 | Windows PC, File share (SMB) | design-pc | 02:00:00:0a:00:2d | 135/MS-RPC, 445/SMB, 3389/RDP | - |
| 192.168.10.50 | Android (ADB) | tvbox | 02:00:00:0a:00:32 | 5555/ADB | - |
| 192.168.10.77 | Unknown | - | 02:00:00:0a:00:4d | - | - |

## 10.20.0.0/24

| IP | Type | Name | MAC | Open ports | Identified as |
|---|---|---|---|---|---|
| 10.20.0.1 | Router/Gateway, SSH | mikrotik | 02:00:00:14:00:01 | 22/SSH, 53/DNS, 80/HTTP, 443/HTTPS, 8291/MikroTik | RouterOS router configuration page |
| 10.20.0.11 | FTP server, SSH | ftp-branch | 02:00:00:14:00:0b | 21/FTP, 22/SSH | 220 (vsFTPd 3.0.5) |
| 10.20.0.15 | CCTV/DVR | cam-gate | 02:00:00:14:00:0f | 80/HTTP, 554/RTSP | Hikvision Web |
| 10.20.0.60 | Windows PC, File share (SMB) | branch-pc | 02:00:00:14:00:3c | 135/MS-RPC, 139/NetBIOS, 445/SMB | - |
