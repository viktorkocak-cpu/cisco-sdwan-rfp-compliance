# Evaluation: sample_rfp_compliance.xlsx

- Requirements scored: 30
- Status accuracy: 87% (26/30)
- Over-claims (assessed Compliant, expert disagrees): 1

## Confusion table (rows = expert, columns = assistant)

| Expected \ Assessed | Compliant | Not compliant | Not verified | Partially compliant |
|---|---|---|---|---|
| Compliant | 23 | 0 | 0 | 2 |
| Not compliant | 0 | 1 | 0 | 1 |
| Not verified | 0 | 0 | 1 | 0 |
| Partially compliant | 1 | 0 | 0 | 1 |

## Disagreements

**SCL-01** - expected *Partially compliant*, got *Compliant*  
A single overlay shall support at least 5,000 branch sites.  
> A single overlay can support up to 10,800 branch sites overall as demonstrated in large global WAN deployments [2], and specific regional designs successfully incorporate 2,500 sites per overlay [1].

**LIC-01** - expected *Compliant*, got *Partially compliant*  
The vendor shall describe the licensing tiers and which features require a higher tier.  
> Cisco Catalyst SD-WAN subscription licensing offers feature tiers such as Cisco DNA Essentials and Cisco DNA Advantage, as well as unified WAN Essentials and WAN Advantage licenses [1, 4]. Specific features and advanced security add-ons like Threat Protection can be selected based on these tiered requirements [4]. However, the provided sources do not comprehensively detail every individual feature tied to each higher tier [1, 4].

**CMP-01** - expected *Compliant*, got *Partially compliant*  
The vendor's cloud-hosted service shall hold a SOC 2 attestation.  
> The Cisco Catalyst SD-WAN security framework includes System and Organization Controls 2 (SOC 2) attestation [1]. Our managed service scope covers the design, deployment, monitoring, and lifecycle management of Cisco Catalyst SD-WAN, including cloud-hosted control components [7]. However, specific compliance applicability depends on whether you select the Cisco-hosted or MSP-hosted deployment model [2, 3].

**OPS-03** - expected *Not compliant*, got *Partially compliant*  
Every branch router model shall include an integrated LTE/5G modem.  
> Small branch store site profiles utilize the C1111-4PLTEEA router which includes an integrated cellular module providing wireless connectivity [1]. However, case studies and design profiles indicate that branch configurations vary considerably across different site types, and not all branch router models are explicitly stated to include an integrated LTE/5G modem [1, 2, 4].
