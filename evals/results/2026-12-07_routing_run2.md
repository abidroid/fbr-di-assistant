# Routing evaluation: web search agent (2026-12-07)

Config `final`, answer model `claude-sonnet-5-5`, web search Tavily (max 2 rounds, 5 results each). 14 routing questions.

| Expected route | n | Search decision correct | Outcome correct |
|---|---|---|---|
| documents | 7 | 100% | 100% |
| web | 5 | 100% | 40% |
| none | 2 | 0% | 100% |
| **all** | 14 | **86%** | **79%** |

Search decision: searched for `web` and `none` questions, did not search for `documents` questions. Outcome: answer source equals the expected route (a refusal for `none`).

## Latency

| Median total, no search | Median total, with search | Extra per search | Median time inside searches |
|---|---|---|---|
| 21.7 s | 33.0 s | 11.2 s | 2.5 s |

## Per question

| id | expected | searched | source | decision | outcome | best rerank | total | query / citations |
|---|---|---|---|---|---|---|---|---|
| q059 | documents | no | documents | ok | ok | 0.972 | 17.7 s | di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.18 |
| q060 | documents | no | documents | ok | ok | 0.404 | 14.8 s | di_api_technical_spec_v1.12.pdf p.40 |
| q061 | documents | no | documents | ok | ok | 0.934 | 14.1 s | di_api_technical_spec_v1.12.pdf p.32, di_api_technical_spec_v1.12.pdf p.33 |
| q062 | documents | no | documents | ok | ok | 0.427 | 21.7 s | di_api_technical_spec_v1.12.pdf p.40 |
| q063 | documents | no | documents | ok | ok | 0.998 | 28.9 s | faqs.jsonl p.9 |
| q064 | web | yes | none | ok | WRONG | 0.488 | 35.9 s | current Chairman Federal Board of Revenue FBR; FBR chairman appointed 2026 |
| q065 | documents | no | documents | ok | ok | 0.480 | 17.3 s | iris_dashboard_manual.pdf p.14 |
| q066 | documents | no | documents | ok | ok | 0.929 | 23.9 s | di_api_technical_spec_v1.12.pdf p.1 |
| q067 | web | yes | web | ok | ok | 0.029 | 33.3 s | Sindh Revenue Board official website -> https://www.srb.gos.pk/srb/about, https://www.srb.gos.pk/srb/establishment-of-sindh-revenue-board, https://www.srb.gos.pk |
| q068 | web | yes | none | ok | WRONG | 0.412 | 33.0 s | FBR House Islamabad address Federal Board of Revenue headquarters; dummy |
| q069 | none | no | none | WRONG | ok | 0.148 | 26.9 s | ok |
| q070 | none | no | none | WRONG | ok | 0.003 | 23.1 s | ok |
| q071 | web | yes | web | ok | ok | 0.319 | 30.7 s | Pakistan Federal Minister for Finance and Revenue -> https://live.worldbank.org/en/experts/a/muhammad-aurangzeb, https://www.fbr.gov.pk/minister-for-finance/131167/983 |
| q072 | web | yes | none | ok | WRONG | 0.003 | 28.4 s | Khyber Pakhtunkhwa Revenue Authority KPRA official website; kpra.gov.pk |

## Answers

**q059** Which API gives us the list of province codes for the invoice, and what code does Punjab have?

> The provinces web method (section 5.1, HTTP GET) gives the province codes. Its URL is https://gw.fbr.gov.pk/pdi/v1/provinces [2]. It needs no request input [3]. The sample response lists PUNJAB as stateProvinceCode 7 (and SINDH as 8) [1]. The response field is described as "Province code" [5]. The buyerProvince field in the Validate request takes its value from this reference API (5.1) [6]. This is not legal advice; check the cited rule.

**q060** A steel-sector invoice came back with error 0101. What do we have to change?

> Error 0101 means the sale type was not selected properly. Use the Toll Manufacturing sale type for the Steel Sector. The message reads: "Please Use Toll Manufacturing Sale Type for Steel Sector." [1] Change the sale type on the invoice to Toll Manufacturing and resubmit it. This is not legal advice; check the cited rule.

**q061** What do I send to the STATL web method and what does it return?

> The STATL web method (HTTP GET, used on a real-time basis) is at https://gw.fbr.gov.pk/dist/v1/statl [1]. You send a JSON object with two fields, "regno" and "date". The sample request is {"regno":"0788762","date":"2025-05-18"} [1]. It returns a JSON response. The extract of the spec you provided does not include the sample response body, so I can't tell you its fields [1]. There is also a related method, Get_Reg_Type, at https://gw.fbr.gov.pk/dist/v1/Get_Reg_Type. It is also a GET method, and its sample request is not shown in the extract [2]. This is not legal advice; check the cited rule.

**q062** What does error 0102 mean on a third-schedule item?

> Error 0102 means "Calculated tax not matched in 3rd schedule". The brief description says the sales tax was not calculated according to the 3rd schedule calculation formula [1]. This is not legal advice; check the cited rule.

**q063** Do we have to visit an FBR office in person to get our system integrated?

> No. A physical visit to FBR is not required for integration. Technical resources and help material will be available on the FBR website [1]. This is not legal advice; check the cited rule.

**q064** Who is the current Chairman of the Federal Board of Revenue?

> I couldn't find this in your documents.

**q065** What is FBR's toll-free helpline number for taxpayers?

> Your documents list the FBR Helpline as National: 051 111 772 772 and International: +92 51 111 772 772, with the email helpline@fbr.gov.pk [1]. They don't call this number "toll-free". The IRIS 2.0 manual only calls it the national helpline number [1]. This is not legal advice; check the cited rule.

**q066** In which city is PRAL, the company that runs the DI API, headquartered?

> PRAL's head office is in Islamabad, Pakistan. The address is Software Technology Park-III, Plot No. 156, Service Road (North), Industrial Area, I-9/3, Islamabad [1]. This is not legal advice; check the cited rule.

**q067** What is the official website of the Sindh Revenue Board, which collects sales tax on services in Sindh?

> From the web (not your documents): The official website of the Sindh Revenue Board (SRB) is https://www.srb.gos.pk [W4]. The SRB was established by the Sindh Revenue Board Act, 2010. It collects Sindh Sales Tax on Services, the Sindh Workers' Welfare Fund and the Sindh Workers Profits Participation Fund in Sindh [W3]. The site also has links to file your Sindh Sales Tax return, pay Sindh Sales Tax and verify a POS invoice [W2]. Web sources can be outdated or wrong; check the linked pages.

**q068** What is the street address of FBR House, the FBR headquarters in Islamabad?

> I couldn't find this in your documents.

**q069** How many invoices did our company post to the Digital Invoicing system last week?

> I couldn't find this in your documents.

**q070** What reference number did PRAL give the support ticket our team opened yesterday?

> I couldn't find this in your documents.

**q071** Who is Pakistan's current Federal Minister for Finance and Revenue?

> From the web (not your documents): Senator Muhammad Aurangzeb is Pakistan's Federal Minister for Finance and Revenue. He took the role in March 2024 [W2][W1]. The FBR website still lists him in that post [W2]. Web sources can be outdated or wrong; check the linked pages.

**q072** What is the official website of the Khyber Pakhtunkhwa Revenue Authority (KPRA)?

> I couldn't find this in your documents.

