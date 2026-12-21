# Dellivery NDR pilot • Discovery note

## Who needs what

Customers want a quick way to correct a missed delivery in their language. The 40-person Gurugram desk needs a queue of unresolved shipments and the ability to interrupt automation. Couriers need one current instruction per shipment. Brands and finance need reliable evidence of avoided returns. The TMS team owns booking and payment links.

## Current process and proposed change

The client brief reports first-attempt failure for about 18% of COD shipments. Agents call from a spreadsheet and reach about 35%, sometimes after a return starts. Each RTO costs ₹150–200. In the 2,000-event pilot export, 757 were unreachable, 462 had address issues, 270 requested later delivery, 266 declined and 245 lacked cash.

Poll open reports and deduplicate by tenant and NDR. Aim for first outreach within 30 minutes of the failed attempt. Use the preferred language when known and adapt to replies. Ask for explicit confirmation before a booking, address change, prepaid switch or return. Check serviceability first. The TMS sends payment links. Never infer cancellation from a courier remark or silence. Send one reminder after 30 minutes and hand off after another 30 minutes without a response. These intervals are pilot assumptions. Stop immediately on opt-out. End abusive exchanges politely.

## Four-week decision

| Measure | Definition and target |
|---|---|
| RTO | Returned shipments / eligible pilot shipments, using the same cohort as the reported 31% baseline. Target below 24%. Confirm baseline denominator with ops. |
| Re-attempt success | Delivered on the next attempt / completed re-attempts. Target above 70%. Report pending attempts separately. |
| Resolution time | Median elapsed time from failed attempt to accepted disposition under two hours. Track open backlog separately. |
| Outreach | Share with a first outgoing message within 30 minutes. Target 100% of eligible reports. Measure customer replies separately. |
| Economics | Total handling and messaging spend / incremental successful deliveries. Review above ₹10. |

Compare matched brand, PIN and reason cohorts against the existing desk process. Join final courier scans before claiming savings. Console rescues are accepted interventions, not verified deliveries. Its timer begins at chat creation. Confirm the final-status feed and actual channel pricing before launch.

## Scope and risks

Pilot scope covers browser chat, TMS polling and writes, live supervision, escalation and replay. Exclude voice calls, collecting payments, compensating customers and making delivery guarantees. Confirm consent, quiet hours, transcript retention and secure distribution of chat links before real outreach.

Lost acknowledgements risk duplicate bookings. Persist the intended write and reuse its idempotency key. Rate limits and changing page boundaries can delay outreach, so repeat full scans. Watch failures and aged cases. Never send customer data to external AI services. Restrict transcript access. Test negation, mixed scripts and ambiguous dates with native speakers before expanding beyond pilot templates.
