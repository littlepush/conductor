# Sub-template editor verification

S3.3.5–S3.3.7 and S3.3.10 compare the actual shared inspector forms to editable Penpot boards at 296 × 620. S3.3.8 compares Template level at 296 × 520 after the named inputs editor was removed. All five use the existing 1% pixel threshold and bounding-box assertions. No deviation budget was added. The committed summary records the final comparison; run instructions and export method are in the musical README and web design index.

The S3.3.8 Penpot board is the source for the new geometry. The committed PNG keeps the unchanged sections from the previous approved export and removes the named-input rows with the same 103 px shift used by the updated board. This avoids changing glyph rasterization when the current Penpot export service uses different font rendering. The final comparison is 0.944%, below the existing 1% threshold.

Browser checks used an isolated Podium data directory and Chrome profile. They covered saving and reloading a call with `each.item`, StepResponse consumption, cancellation and save-before-open navigation, parent compatibility rejection with retained input declarations, mobile I/O and Advanced, and the paper skin. An intercepted 503 response additionally checked that Save and open preserves the current parent draft and displays the error inside the dialog. Keyboard Escape cancels a type change.

The existing Python sub-template tests cover execution snapshots and parent revalidation. New frontend tests cover source preservation, field removal on explicit type changes, empty declarations, mapping source renames, paginated loading, stale responses, missing references and change confirmation.


Issue #249: the I/O output action, Advanced Format retries and transition Conversation controls have updated Penpot exports. Desktop checks saved a boolean output, two retries and New, then reloaded the template. Mobile checks reopened the transition, selected Reuse and verified persistence, then saved a boolean output condition without converting its value to a string. The shared output editor and transition panel were visually inspected at 390px width. Backend tests cover default Reuse, explicit New, nested calls, internal history changes, recovery, atomic history writes, schema migration, and formatting before routing.
