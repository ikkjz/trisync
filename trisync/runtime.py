"""TriSync 运行入口：启动发现、Peer Node 与本地控制面板。"""
from __future__ import annotations

import time

from . import config
from .discovery import Discovery
from .node import PeerNode
from .web_app import WebApp


def main() -> None:
    cfg = config.load_config()
    discovery = Discovery(cfg)
    node = PeerNode(cfg)
    web = WebApp(cfg, discovery, node)

    discovery.start()
    node.start()
    web.start()

    print(f"TriSync 控制面板: http://127.0.0.1:{cfg['control_http_port']}")
    print(f"Peer Node: TCP {cfg['listen_port_tcp']} / UDP {cfg['listen_port_udp']}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        web.stop()
        node.stop()
        discovery.stop()


if __name__ == "__main__":
    main()
