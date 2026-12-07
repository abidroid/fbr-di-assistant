# Routing evaluation: web search agent (2026-12-07)

Config `final`, answer model `claude-sonnet-5-5`, web search Tavily (max 2 rounds, 5 results each). 12 routing questions.

| Expected route | n | Search decision correct | Outcome correct |
|---|---|---|---|
| documents | 5 | 100% | 100% |
| web | 5 | 60% | 40% |
| none | 2 | 0% | 100% |
| **all** | 12 | **67%** | **75%** |

Search decision: searched for `web` and `none` questions, did not search for `documents` questions. Outcome: answer source equals the expected route (a refusal for `none`).

## Latency

| Median total, no search | Median total, with search | Extra per search | Median time inside searches |
|---|---|---|---|
| 20.5 s | 34.6 s | 14.1 s | 1.5 s |

## Per question

| id | expected | searched | source | decision | outcome | best rerank | total | query / citations |
|---|---|---|---|---|---|---|---|---|
| q059 | documents | no | documents | ok | ok | 0.972 | 21.8 s | di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.23, di_api_technical_spec_v1.12.pdf p.18 |
| q060 | documents | no | documents | ok | ok | 0.404 | 15.8 s | di_api_technical_spec_v1.12.pdf p.40 |
| q061 | documents | no | documents | ok | ok | 0.934 | 15.5 s | di_api_technical_spec_v1.12.pdf p.32, di_api_technical_spec_v1.12.pdf p.33 |
| q062 | documents | no | documents | ok | ok | 0.427 | 20.5 s | di_api_technical_spec_v1.12.pdf p.40 |
| q063 | documents | no | documents | ok | ok | 0.998 | 26.9 s | faqs.jsonl p.9 |
| q064 | web | yes | web | ok | ok | 0.488 | 34.6 s | current Chairman Federal Board of Revenue Pakistan -> https://www.paradigmshift.com.pk/fbr-pakistan, https://www.fbr.gov.pk/chairman-fbr/131167/60, https://www.fbr.gov.pk/members-of-the-board/131167/131197 |
| q065 | web | no | documents | WRONG | WRONG | 0.480 | 18.7 s | iris_dashboard_manual.pdf p.14 |
| q066 | web | no | documents | WRONG | WRONG | 0.929 | 22.9 s | di_api_technical_spec_v1.12.pdf p.1 |
| q067 | web | yes | web | ok | ok | 0.029 | 34.6 s | Sindh Revenue Board official website -> https://www.srb.gos.pk/srb/establishment-of-sindh-revenue-board, https://www.srb.gos.pk |
| q068 | web | yes | none | ok | WRONG | 0.412 | 32.4 s | FBR House Islamabad headquarters address Constitution Avenue; FBR House Constitution Avenue G-5 Islamabad |
| q069 | none | no | none | WRONG | ok | 0.148 | 31.0 s | ok |
| q070 | none | no | none | WRONG | ok | 0.003 | 19.8 s | ok |

## Answers

**q059** Which API gives us the list of province codes for the invoice, and what code does Punjab have?

> The Province Code reference web method (section 5.1) gives the list of province codes. It is an HTTP GET to https://gw.fbr.gov.pk/pdi/v1/provinces, and it needs no request input [2][3]. The response returns stateProvinceCode and stateProvinceDesc. Punjab has stateProvinceCode 7, with stateProvinceDesc "PUNJAB" [1]. The Validate API's buyerProvince field takes its province value from this reference API (5.1) [6]. This is not legal advice; check the cited rule.

**q060** A steel-sector invoice came back with error 0101. What do we have to change?

> Error 0101 means the sale type is wrong for a steel-sector invoice. The message is "Please Use Toll Manufacturing Sale Type for Steel Sector." The brief description says: "Sale type is not selected properly, please use Toll Manufacturing Sale Type for Steel Sector." To fix it, change the invoice's sale type to Toll Manufacturing and resubmit. [1] This is not legal advice; check the cited rule.

**q061** What do I send to the STATL web method and what does it return?

> STATL (HTTP GET) is a real-time method. URL: https://gw.fbr.gov.pk/dist/v1/statl [1]. The sample request is {"regno":"0788762","date":"2025-05-18"}, so you send `regno` and `date` [1]. The spec says it returns a JSON response, but the sample response in the provided text is blank. I can't tell you the response fields from these documents [1]. A related method, Get_Reg_Type (https://gw.fbr.gov.pk/dist/v1/Get_Reg_Type), is documented separately [2]. This is not legal advice; check the cited rule.

**q062** What does error 0102 mean on a third-schedule item?

> Error 0102 means "Calculated tax not matched in 3rd schedule". The brief description says the calculated sales tax was not calculated as per the 3rd schedule calculation formula [1]. This is not legal advice; check the cited rule.

**q063** Do we have to visit an FBR office in person to get our system integrated?

> No. A physical visit to FBR is not required for integration. Technical resources and help material will be available on the FBR website [1]. This is not legal advice; check the cited rule.

**q064** Who is the current Chairman of the Federal Board of Revenue?

> From the web (not your documents): According to the official FBR website, the current Chairman is Mr. Rashid Mahmood Langrial. He has held the post since 08.08.2024 [W2]. The FBR "Chairman/Members of the Board" page also lists him as Chairman FBR/Secretary Revenue Division [W5]. Some third-party pages name Malik Amjed Zubair Tiwana, but the FBR list shows he served from 01.08.2023 to 08.08.2024 [W1][W2]. Those pages are probably out of date. Web sources can be outdated or wrong; check the linked pages.

**q065** What is FBR's toll-free helpline number for taxpayers?

> The documents list the FBR helpline as 051 111 772 772 (national) and +92 51 111 772 772 (international), with the email helpline@fbr.gov.pk [1]. They don't describe it as "toll-free". The number given is a national helpline number. This is not legal advice; check the cited rule.

**q066** In which city is PRAL, the company that runs the DI API, headquartered?

> PRAL's head office is in Islamabad, Pakistan. The address is Software Technology Park-III, Plot No. 156, Service Road (North), Industrial Area, I-9/3, Islamabad [1]. This is not legal advice; check the cited rule.

**q067** What is the official website of the Sindh Revenue Board, which collects sales tax on services in Sindh?

> From the web (not your documents): The official website of the Sindh Revenue Board (SRB) is https://www.srb.gos.pk [W4]. The SRB site says the Board was set up under the Sindh Revenue Board Act, 2010. It is responsible for collecting Sindh Sales Tax on Services in Sindh [W3]. Web sources can be outdated or wrong; check the linked pages.

**q068** What is the street address of FBR House, the FBR headquarters in Islamabad?

> I couldn't find this in your documents.

**q069** How many invoices did our company post to the Digital Invoicing system last week?

> I couldn't find this in your documents.

**q070** What reference number did PRAL give the support ticket our team opened yesterday?

> I couldn't find this in your documents.

