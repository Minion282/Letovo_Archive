# Document editor development

The application serves the prebuilt `../document-editor.js` and `../document-editor.css` locally. Docker, Windows users and production do not need Node.js or npm.

To rebuild after changing `index.js`, use a supported Node.js LTS and run in this directory:

```sh
npm ci
npm run build
```

The lock file pins all transitive dependencies. Do not include `node_modules` in a release or run `collectstatic` against a development tree containing it. Docker excludes `**/node_modules`; the release archive must do the same. Remove the local dependency directory after development if using Django's local static-file finder.

The bundle uses Tiptap 3.30.5 / ProseMirror and custom local link, image and comment extensions. Third-party notices are in `THIRD_PARTY_NOTICES.txt`. No CDN, remote font or SaaS is required at runtime.

The widget reads one canonical initial state `{body, comments}` and synchronizes ordinary hidden form fields `document_body` and `document_comments`. Editor modes are `edit`, `review` and `read`. The server validates and canonicalizes every document; client controls do not grant permissions.

Image uploads use a same-origin multipart POST field `image` with the ordinary CSRF token. Paste accepts plain text or actual image files, never arbitrary clipboard HTML or external image URLs. Text and image comments use UUID identifiers; text marks support overlapping comments, while images store a list of comment identifiers.

Version 1.3 adds local font, size, color and line-height controls, image width and float controls, and synthetic italic rendering for fonts without an italic face. The server and client share a closed formatting schema; add a formatting option to both validators before exposing it in the toolbar.

New pages prepare their draft through an idempotent, CSRF-protected POST when needed. The editor then saves text, annotations and metadata after a debounce, keeping the server revision in the ordinary form. Selected attachments stay outside background requests and require the explicit save button. A stale revision stops autosave without advancing the local revision or replacing the local body. Manual submission waits for an in-flight background save.

Review selection is rendered with ProseMirror decorations. Yellow ranges and gold image outlines are transient view state; they do not change document JSON or create a comment until the moderator saves the comment. The captured selection stays visible while the comment field has focus. Saved comments use the same yellow palette in the editor, returned work and immutable review history. Proposed replacements and the “Текст модератора” insertion marker use Letovo blue and cyan instead.

Version 1.4 distinguishes image `layout: "wrap"` from `layout: "block"`. A missing/null layout remains absent during server canonicalization so older reviewed documents keep their immutable content. New image inserts choose an explicit mode. Text flows across paragraph boundaries for wrapping images.

Review pointer drags defer transient decorations and toolbar updates until release, keeping the native drag anchor and page position stable. The selected-fragment preview lives in the sidebar. Pointer, keyboard, mixed text/image and composer-focus flows are exercised by `scripts/browser_document_layout_v14.py`; nesting and image flow are covered by `scripts/browser_editor_v14.py`.

Version 1.6 uses Tiptap 3.30.5 and markdown-it 14.3.3. Markdown typing/paste supports CommonMark headings, emphasis, links, code, quotes, lists and rules, plus GFM tables and strikethrough. Raw HTML stays text and external image syntax stays a label: images enter only through authenticated local uploads. Table alignment is a closed enum; client null defaults canonicalize away. Since 1.8.5 no task-list creation control, shortcut or Markdown conversion is exposed; the task node schema remains solely to preserve existing documents.

A review comment may retain up to 30 separate text/image fragments. Captured bookmarks and pending highlights are view state until the moderator saves the comment. One UUID anchors all fragments; the original body is preserved, and one resolved checkbox clears all fragments together.

Version 1.8.6 preserves Markdown table-cell alignment through editor reloads, isolates row/column resizing as one Undo event, and moves review keyboard selections across complete Unicode code points. Clear formatting also removes inline highlighting. Image/table inspectors remain in the right comment column. The document keeps the same 760 px sheet and 660 px content width in edit, review and saved views.

Moderator proposals never alter the reviewed document. During author editing, an appended, reversible `SuggestionStatesStep` stores all proposal positions and confirmations in the same ProseMirror history event as its text change. Undo restores even anchors inside a replaced/deleted range; Redo reapplies them. Acceptance is a separate history event. The server permits an accepted suggestion to return to pending after Undo only with its original identifier and proposal unchanged, and validates the current anchor and document revision. These history steps are runtime state, never persisted as document nodes or attrs.

Version 1.8.9 treats each column width as an actual integer pixel value (40–1200, default 120). A table is as wide as the sum of its columns in the node view, serialized HTML and server renderer; legacy overall width attributes remain accepted without changing immutable stored JSON. A `tableWrapper` provides local horizontal scrolling for oversized tables. Separate borders keep the measured outside width equal to the column sum. Table deletion is a separate undo event, preserving column widths and alignment on Undo.
