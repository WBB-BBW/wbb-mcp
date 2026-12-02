# MCP工具一览

当前公开版提供32个工具。以下说明从实际运行工具注册生成；输入以客户端发现的JSON Schema为准。

| 工具 | 说明 |
|---|---|
| `build_review_evidence` | Create reference/output boards and selected crop overlays from this job's frozen reference. Binds evidence hashes to a new review token; not automatic similarity grading or image registration. |
| `capabilities` | List implemented capabilities separately from reference-only recipes; does not launch Adobe. |
| `diagnose_illustrator_state` | Read pending Illustrator marker and owned output evidence; never retry or clear it. |
| `get_job` | Read saved job status, exact copy, revision ancestry and output paths without opening Adobe. Running/uncertain jobs require inspection, never automatic retry. |
| `get_poster_checks` | Read and recheck poster effect/move/background and bound PNG recomposition evidence; never opens Photoshop. |
| `get_production_steps` | Describe verified background, object IDs and reopen evidence for step captions. Not a screen recording or a fabricated operation log. |
| `get_review_packet` | Return exact preview/reference paths and an artifact-bound review token. Client must actually view images and inspect spelling, silhouettes, material, layout and editability before recording observations. |
| `get_runtime_identity` | Identify this running build, instance, tool contracts and roots; never launches Adobe. |
| `get_version_tree` | List ancestors and descendant versions with hash-verified preview paths. |
| `import_asset` | Import one explicitly selected local PNG/JPEG into the workspace. Returns a content-addressed asset ID. |
| `inspect_recovery` | Check native-complete Photoshop postprocessing recovery eligibility; no Adobe launch or marker clearing. |
| `inspect_vector_geometry` | Inspect areas, topology and bounded tangent/curvature/short-segment review candidates by object/shape/node ID. Intentional corners need client review; no automatic artistic judgment or Illustrator launch. |
| `inspect_vector_reference` | Inspect imported reference dimensions, transparency and sampled colors. Client vision must supply semantic shape design. |
| `list_jobs` | Find existing jobs by title or exact text; returns newest matches, IDs and revision ancestry. Does not launch Adobe. |
| `package_delivery` | Package the verified PSD, preview, independent layers, input assets and optional videos with SHA-256 manifest. |
| `package_vector` | Package verified AI/PDF, optional SVG, lettering copy and reports in a new archive. |
| `plan_vector_revision` | Preview limited object/shape-ID edits with SVG overlays and a parent-bound token; no Adobe or job writes. |
| `prepare_lettering` | Prepare custom hand-lettered vector contours: one independent glyph per character, exact copy checked. Not font recoloring or TTF/OTF generation. |
| `prepare_poster` | Validate a poster manifest and freeze input hashes in a new job. Does not open Photoshop. |
| `prepare_styled_lettering` | Freeze exact text, isolated transparent glyph assets and references. Default binds the two bundled style JPEGs. Creates complete bases, bitmap smart objects and native Hue/Saturation via render_poster. No image generation or auto-segmentation. |
| `prepare_vector` | Freeze a semantic Bezier scene for native Illustrator reconstruction. Does not launch Adobe or auto-trace raster pixels. |
| `record_visual_review` | Record client/user visual observations against a current review token. Any failed criterion blocks packaging; revisions need their own review. This records inspection and does not automatically judge images or measure similarity. |
| `recover_postprocess` | Resume failed Photoshop postprocessing from complete verified native outputs, under native/job locks. Never relaunch Adobe or clear uncertain markers. |
| `refresh_native_version` | Prepare a traceable new Photoshop version with the same layout for current individual export contracts. Does not open Adobe; render/review the child. Old random textures cannot be reconstructed exactly. |
| `render_layer_video` | Build a silent group or per-object entrance animation with finite scale/rotation and optional captions from verified native PNG exports; validate decoding and final frame. Not a screen recording. |
| `render_poster` | Execute a prepared job in a new Photoshop document, export PSD/PNG/layers and reopen to verify. Failure is retained; no automatic retry. |
| `render_vector` | Make a new native Illustrator file from prepared curves, save AI/PDF, optionally SVG, reopen and verify paths/gradients/no raster. |
| `revise_lettering` | Prepare a new version by stable glyph ID: replace asset/crop, set rotation, move, scale visible width, recolor or resize canvas. Width is the final rotated visible width; x/y its top-left. Replacement clears old crop unless supplied. Preserves parent; requires render/review. Baked spray/highlights stay bitmap. |
| `revise_poster` | Prepare a new ordinary poster version by stable asset/text IDs. Replace one asset/crop, transform, change supported effects or text, resize canvas. No existing document mutation; unrelated spec objects preserved. Render and inspect the child before delivery. |
| `revise_vector` | Create a child vector version with explicit palette, mirror, straight simplification or bounded closed-curve replacement/specified-node smoothing/cubic merge. Render and visually review; no automatic corner selection. |
| `verify_poster` | Recheck output hashes and dimensions and return the native verification evidence; does not grade visual similarity. |
| `verify_vector` | Check vector artifact hashes and native/PDF evidence. Visual resemblance still requires inspection. |
