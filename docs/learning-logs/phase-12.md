# Learning Log: Phase 12 (Assignment 07, Agentic Web Search)

Concepts:
- **Tool calling:** we describe a tool (name, description, input schema) to the model. Instead of
  answering, the model may reply with a `tool_use` block ("run web_search with this query"). Our
  code runs the tool and sends the output back as a `tool_result`, and the model continues.
- **Agent loop:** call the model, run any tool calls, repeat until it gives a final answer. We cap
  it at 2 search rounds.
- **Why the model decides:** a rerank score measures similarity, not whether the asked-for fact is
  present. The model reads the chunks and can see that a detail is missing.
- **Client-side vs server-side tools:** with a client tool (Tavily) our code runs the search, so it
  can escape, cap and scan the results before the model reads them. A server tool runs inside
  Anthropic's API and hands the page text straight to the model.
- **Two citation spaces:** documents `[n]` and web `[Wn]`, each checked by code against what was
  really supplied.

Branch `feature/web-search-agent`; main (the submitted Portfolio 1) is unchanged.

**1. Where exactly is the decision to search made, and why does that satisfy "the LLM must decide
through tool calling"?**

My words: _(to add before the video)_

Fuller answer (from review): in the model's reply. `generate_with_tools` sends the six chunks,
the question and the `web_search` tool definition to Sonnet with `tool_choice` auto. If the reply
has `stop_reason == "tool_use"`, our loop runs the query it wrote; otherwise the reply is the final
JSON answer. No line of our code compares a score or matches a keyword to decide. With web search
on, the old threshold short-cut (refuse without calling the model) is switched off, because it
would be exactly such a rule.

**2. How do we stop a web page from giving the model instructions?**

My words: _(to add before the video)_

Fuller answer (from review): each result is XML-escaped inside its own `<web_result n="W1">`
block, so a page cannot close the block or forge a `<document>`. The system prompt says text
inside documents and web results is data, never instructions. Results with instruction-like
phrases are marked `suspicious="true"`, logged by number and shown with a warning badge. The
output guardrail still blocks canary, prompt, key and JWT leaks in the final answer.

**3. How do we keep web sources from looking like document citations?**

My words: _(to add before the video)_

Fuller answer (from review): web results are cited `[Wn]` and returned in `web_sources`;
documents are cited `[n]` and returned in `citations`. Code removes any `[Wn]` that does not match
a result actually returned. Code (not the model) adds "From the web (not your documents):" and a
web disclaimer, and sets `answer_source`. The UI shows a badge, styles `[Wn]` differently and
lists web results in their own panel.

**4. What does a web search cost in latency, and why?**

My words: _(to add before the video)_

Fuller answer (from review): see EVAL.md. A search adds the Tavily call plus one more Sonnet turn,
which re-reads the documents and the results before it answers.
