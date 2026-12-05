**REVIEW_MANUAL — M15 buy, opposing H1 research, failed D1 research** → `REVIEW_MANUAL`  
> Available for manual review (not an order). Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: RE_APPROVED_AND_UNRESTRICTED. Agreeing strategies: EURUSD trend_continuation@M15. Opposing research-only strategies (context, not a veto): EURUSD trend_continuation@H1. Research-only members incomplete (informational, not part of the decision): EURUSD D1. A human may review it; no order has been or will be placed.

**WAIT — high-impact USD event inside the window** → `WAIT`  
> Wait. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: CALENDAR_EVENT_WINDOW. Agreeing strategies: EURUSD trend_continuation@M15.

**WAIT — calendar unavailable** → `WAIT`  
> Wait. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: CALENDAR_UNAVAILABLE. Agreeing strategies: EURUSD trend_continuation@M15.

**REJECT — expired proposal (resolver input)** → `REJECT`  
> Rejected. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: PROPOSAL_EXPIRED. Agreement could not be established: no strategy decisions were recorded for the subject.

**REJECT — opposite actionable M15 opportunities (resolver input)** → `REJECT`  
> Rejected. Subjects: trend_continuation on EURUSD M15 (bullish); range_reversal on EURUSD M15 (bearish). Reason codes: UNRESOLVED_CONFLICT. Agreement could not be established: no strategy decisions were recorded for the subject.

**NO_TRADE — production costs (RE unverified)** → `NO_TRADE`  
> No trade. Reason codes: NOT_ACTIONABLE_UNVERIFIED_RESEARCH. Qualified strategies: EURUSD bullish: trend_continuation@M15.

**NO_TRADE — M15 failed, H1 RE-approved (research only)** → `NO_TRADE`  
> No trade. Reason codes: DECISION_MEMBER_INCOMPLETE, NOT_ACTIONABLE_APPROVED_RESEARCH_ONLY. Qualified strategies: EURUSD bullish: trend_continuation@H1.
