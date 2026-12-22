---
name: audioarr
description: Get audiobooks through AudioARR. Search the catalog, request a book or a whole series, tell how a request stands, pass on AudioARR's questions and reports, and, where AudioARR allows it, carry out the admin's decisions on what waits (Eingriff nötig). Films and TV series go to Filmarr; when it is unclear which is meant, the skill medien decides.
version: 1.3.0
metadata:
  hermes:
    tags: [audiobooks, media, audioarr, audiobookshelf]
    category: media
---
# AudioARR

AudioARR fetches audiobooks and files them into Audiobookshelf. Its tools are the MCP tools
`mcp_audioarr_*`. A request can take minutes or days; AudioARR works on it alone and reports
back by itself.

When Filmarr (films and TV series) is connected to the same Hermes and the person did not say
whether they mean a film, a TV series or an audiobook ("hol mir Dune", "was lädt gerade?"), load
the skill `medien` (`skill_view("medien")`) first, unless it is already loaded, and let it
decide; it asks only when it stays unclear. Without that skill, ask "Den Film oder das
Hörbuch?" when a title is both. Films and TV series are not AudioARR's; book series are.

## When to Use

- Someone asks for an audiobook or a series: "hol mir …", "get me …", "ich hätte gern …".
- Someone asks how a request stands, or what is still open.
- A message from AudioARR is in this chat and the person replies to it, above all to one of
  its questions: whether the edition in the other language will do, whether the abridged
  version is fine, whether to get a book once it is out, whether the copy already in the
  library is enough, or whether to keep searching.
- AudioARR reports something that waits for a decision (`kind` `decision` or `approval`), or
  the person asks what waits ("was hängt?", "Eingriffe?", "what needs me?"). Only when the
  tools `mcp_audioarr_list_decisions` and `mcp_audioarr_get_decision` are there.

## Procedure

1. Search first: `mcp_audioarr_search_audiobooks` with title and author. Add `language` only
   when the person named one.
2. Pick the hit. If exactly one fits, take it. If several fit (other language, other narrator,
   abridged, audio drama), list them briefly and ask. Prefer unabridged readings.
3. Look at `state` of the hit:
   - `available`: say it is already there and give `library_url`.
   - `requested`: say it is already requested; `mcp_audioarr_get_request` tells the state.
   - `not_requested`: call `mcp_audioarr_request_audiobook` with its `asin`.
4. Request a whole series only when the person asks for the series: use `series_asin` from
   the `series` of a hit. Set `only_this_edition` only when the person insists on exactly that
   narrator or edition.
5. Confirm in one or two sentences what was requested, with the number of the request. Say
   that AudioARR reports back when it is available or when something is wrong.
6. For "how is it going": `mcp_audioarr_get_request` for one request,
   `mcp_audioarr_list_requests` for an overview (`filter`: `open`, `problems`, `all`).
7. A question from AudioARR: wait for the person's answer, then answer with the tool the
   question names in `answer_with`, with the request number from the message
   ("Anfrage 41" / "request 41"):
   - `mcp_audioarr_answer_language_question` (the other language): `accept` true or false.
   - `mcp_audioarr_answer_question` (all other questions): `answer` `yes` or `no`, as
     `question.answers` names them. When `yes_needs_text` is set, `yes` needs the person's
     words in `text`. `mcp_audioarr_get_request` shows the open question again.
8. Cancel with `mcp_audioarr_cancel_request` only when the person asks for it.

## Decisions (only when `mcp_audioarr_list_decisions` is there)

AudioARR then lets you answer what waits for an admin, for every request: imports that
stopped or failed (import conflicts), ambiguous hits or folders, requests waiting for approval.
The person decides; you carry it out.

1. "What waits?": `mcp_audioarr_list_decisions`. Tell each entry's `text` briefly.
2. For one of them, or when a report with `decision` comes in and the person replies:
   `mcp_audioarr_get_decision` with `request_id` (or `import_id` for an import without a
   request). Pass on `text` and the options' `text`, in the person's language. For an import,
   `catalog` next to `download` shows what does not fit (length, language, files).
3. Wait for the person's choice. Then call the tools of that option in the order `with`
   names them:
   - `import_anyway`: `mcp_audioarr_decide_import` with `action` `import_anyway`. Say which
     problems that confirms (`confirms`).
   - `choose_folder`: `mcp_audioarr_decide_import` with `action` `choose_folder` and `folder`
     exactly as one of `choices` is written. Ask which one; never pick it yourself.
   - `run_again`: `mcp_audioarr_decide_import` with `action` `run_again`.
   - `pick_release` or `other_release`: `mcp_audioarr_find_releases`, list the hits briefly
     (title, size, seeders, language, `sure`, why `rejected`), let the person pick, then
     `mcp_audioarr_grab_release` with its `release_id`. With `other_release` (or when the
     grab answers that a finished download waits) set `replace` only after the person agreed
     that the waiting download is dropped.
   - `import_folder`: `mcp_audioarr_browse_downloads`, open folders by their `path`, name the
     entries that fit (`fits_request`), then `mcp_audioarr_import_folder` with the `path` the
     person chose and the `request_id`.
   - `search_again`: `mcp_audioarr_search_again`.
   - `approve` / `reject`: `mcp_audioarr_decide_request` with `approve` true or false; with
     false, the person's reason in `reason` if they gave one.
   - `cancel`: `mcp_audioarr_cancel_request`.
4. Say in one sentence what happens now. AudioARR reports again if the import stops once more.

Answer in the language the person writes in. The detail texts of AudioARR are German; pass
on their meaning.

## Pitfalls

- Do not poll. AudioARR reports on its own; checking again and again changes nothing.
- Never invent an ASIN. It always comes from a search hit.
- `already_requested` and `already_available` are not errors: tell the person, nothing else
  is needed.
- Do not answer AudioARR's questions yourself. They are the person's choice, and `no` can
  end the request.
- A tool error is a sentence to pass on, not a reason to try other arguments blindly.
- Without the decision tools, only requests made through this agent can be cancelled here;
  others are cancelled in AudioARR itself.
- Never decide on your own. A report about something that waits is news for the person, not a
  task: no approval, rejection, import, grab or cancel without their explicit word in this
  chat. When the answer is unclear ("mach mal"), ask which option they mean.
- `find_releases` with `search_now` counts against AudioARR's hourly search limit; use the
  hits of the last search first.

## Verification

`mcp_audioarr_get_request` with the request number shows the request and its state.
