# Talent Market Scout — Graph Architecture

Generated from `talent_scout.graph.build_graph().get_graph().draw_mermaid()`.

```mermaid
graph TD
	__start__ --> intake_request;
	analyse_batch --> merge_analysis;
	approve_plan --> fetch_postings;
	ask_user --> assess_request;
	assess_request -.-> ask_user;
	assess_request -.-> plan_search;
	broaden_search --> fetch_postings;
	compute_stats --> write_brief;
	dispatch_batches --> analyse_batch;
	fetch_postings -.-> broaden_search;
	fetch_postings -.-> dispatch_batches;
	intake_request --> assess_request;
	merge_analysis --> compute_stats;
	plan_search --> approve_plan;
	validate_brief -.-> finalize;
	validate_brief -.-> write_brief;
	write_brief --> validate_brief;
	finalize --> __end__;
```
