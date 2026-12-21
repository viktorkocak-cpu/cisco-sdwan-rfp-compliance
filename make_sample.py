"""Builds samples/sample_rfp.xlsx - a fictitious SD-WAN RFP used for the demo and evaluation."""

from pathlib import Path

import pandas as pd

REQUIREMENTS = [
    ("ARC-01", "Architecture", "Mandatory", "The solution shall separate the management, control and data planes, with centralized management and policy and distributed data-plane forwarding at each site."),
    ("ARC-02", "Architecture", "Mandatory", "The control components shall be available both as a vendor-hosted cloud service and for on-premises deployment in the customer's data centers."),
    ("ARC-03", "Architecture", "Desirable", "The solution shall support a hierarchical, multi-region overlay design for a global network with regional hubs and a core region."),
    ("ARC-04", "Architecture", "Mandatory", "The solution shall support end-to-end segmentation of traffic into multiple isolated VPNs/VRFs across the WAN."),
    ("HA-01", "High availability", "Mandatory", "The control plane shall remain operational after the failure of any single controller instance, without impact on data-plane forwarding."),
    ("HA-02", "High availability", "Mandatory", "Branch sites shall support dual-router high availability with automatic failover of WAN transports between the two routers."),
    ("HA-03", "High availability", "Mandatory", "The management system shall support clustering and disaster recovery across two geographically separate data centers."),
    ("HA-04", "High availability", "Desirable", "Edge devices shall detect a failed WAN path and move traffic to an alternate path in less than one second."),
    ("SCL-01", "Scale", "Mandatory", "A single overlay shall support at least 5,000 branch sites."),
    ("SCL-02", "Scale", "Mandatory", "The vendor shall document the compute resources (vCPU, RAM, storage) required for the control components for each deployment size."),
    ("TRF-01", "Traffic management", "Mandatory", "The solution shall steer application traffic dynamically based on measured loss, latency and jitter against configurable SLA classes."),
    ("TRF-02", "Traffic management", "Mandatory", "The solution shall provide direct internet access at branches with local breakout for selected SaaS applications."),
    ("TRF-03", "Traffic management", "Desirable", "The solution shall optimize Microsoft 365 traffic by selecting the best-performing path per site."),
    ("SEC-01", "Security", "Mandatory", "Edge devices shall provide an integrated application-aware firewall, intrusion prevention (IPS) and URL filtering."),
    ("SEC-02", "Security", "Mandatory", "All data-plane traffic between sites shall be encrypted with IPsec using AES-256."),
    ("SEC-03", "Security", "Mandatory", "The solution shall integrate with cloud security services (SSE/SIG) using automatically provisioned tunnels."),
    ("SEC-04", "Security", "Mandatory", "Administrative access shall support role-based access control and external AAA (RADIUS or TACACS+)."),
    ("SEC-05", "Security", "Desirable", "The vendor shall provide hardening guidance for the control components, including restricting management access."),
    ("CLD-01", "Cloud", "Mandatory", "The solution shall extend the SD-WAN fabric into AWS, Microsoft Azure and Google Cloud with automated deployment of virtual routers."),
    ("CLD-02", "Cloud", "Desirable", "The solution shall support site-to-cloud connectivity through a colocation or cloud interconnect provider such as Equinix or Megaport."),
    ("MGT-01", "Management", "Mandatory", "All configuration, policy and monitoring shall be performed from a single centralized management GUI."),
    ("MGT-02", "Management", "Mandatory", "The management system shall expose a REST API for automation and third-party integration."),
    ("MGT-03", "Management", "Mandatory", "New branch devices shall support zero-touch provisioning."),
    ("LIC-01", "Licensing", "Mandatory", "The vendor shall describe the licensing tiers and which features require a higher tier."),
    ("LIC-02", "Licensing", "Desirable", "The solution shall be available with perpetual per-site licenses without a recurring subscription."),
    ("CMP-01", "Compliance", "Mandatory", "The vendor's cloud-hosted service shall hold a SOC 2 attestation."),
    ("CMP-02", "Compliance", "Desirable", "The edge platforms shall be FIPS 140-3 validated."),
    ("OPS-01", "Operations", "Mandatory", "The vendor shall provide a 24x7 network operations center with a 15-minute response time for priority 1 incidents."),
    ("OPS-02", "Operations", "Mandatory", "Software upgrades of edge devices shall be performed from the central management system without a site visit."),
    ("OPS-03", "Operations", "Desirable", "Every branch router model shall include an integrated LTE/5G modem."),
]

if __name__ == "__main__":
    df = pd.DataFrame(REQUIREMENTS, columns=["ID", "Category", "Priority", "Requirement"])
    df["Expected status"] = ""  # filled in by a human expert, used by evaluate.py
    out = Path("samples/sample_rfp.xlsx")
    out.parent.mkdir(exist_ok=True)
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Requirements", index=False)
        sheet = writer.sheets["Requirements"]
        for col, width in zip("ABCDE", [10, 18, 12, 90, 20]):
            sheet.column_dimensions[col].width = width
    print(f"Saved {out} ({len(df)} requirements)")
