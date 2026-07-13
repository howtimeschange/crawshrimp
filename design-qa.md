# Task 10 Design QA

source visual truth path:
- `.superpowers/sdd/task-10-source-evidence/source-1.png`
- `.superpowers/sdd/task-10-source-evidence/source-2.png`
- `.superpowers/sdd/task-10-source-evidence/source-3.png`
- `.superpowers/sdd/task-10-source-evidence/source-4.png`
- `.superpowers/sdd/task-10-source-evidence/source-5.png`

implementation screenshot path:
- `.superpowers/sdd/task-10-render-expanded.png`
- `.superpowers/sdd/task-10-render-collapsed.png`
- `.superpowers/sdd/task-10-render-attachments.png`
- `.superpowers/sdd/task-10-render-attachment-remove.png`
- `.superpowers/sdd/task-10-render-after-send.png`
- `.superpowers/sdd/task-10-render-narrow.png`
- `.superpowers/sdd/task-10-review-fix-render-expanded.png`
- `.superpowers/sdd/task-10-review-fix-render-collapsed.png`
- `.superpowers/sdd/task-10-review-fix-render-attachments.png`
- `.superpowers/sdd/task-10-review-fix-render-after-send.png`
- `.superpowers/sdd/task-10-review-fix-render-narrow.png`

viewport:
- Desktop expanded/collapsed: 1440 x 1024.
- Narrow: 390 x 844.

state:
- Browser Workspace expanded and collapsed.
- Composer staged with image, markdown document, and xlsx sheet attachments.
- Attachment remove state.
- Successful send state with staged attachments cleared.

full-view comparison evidence:
- `.superpowers/sdd/task-10-comparison-collapsed-full.png`
- `.superpowers/sdd/task-10-comparison-attachments-full.png`
- `.superpowers/sdd/task-10-review-fix-comparison-expanded-full.png`
- `.superpowers/sdd/task-10-review-fix-comparison-collapsed-full.png`
- `.superpowers/sdd/task-10-review-fix-comparison-attachments-full.png`
- `.superpowers/sdd/task-10-review-fix-comparison-narrow-full.png`

focused region comparison evidence:
- `.superpowers/sdd/task-10-comparison-collapsed-focused.png`
- `.superpowers/sdd/task-10-comparison-attachments-focused.png`
- `.superpowers/sdd/task-10-review-fix-comparison-expanded-focused.png`
- `.superpowers/sdd/task-10-review-fix-comparison-collapsed-focused.png`
- `.superpowers/sdd/task-10-review-fix-comparison-attachments-focused.png`
- `.superpowers/sdd/task-10-review-fix-comparison-narrow-focused.png`

primary interactions tested:
- Toggle Browser Workspace expanded/collapsed.
- Add attachments through safe `window.cs.agent.selectAttachments` stub.
- Render image thumbnail, markdown card, and spreadsheet card.
- Remove one document attachment without dropping valid image/sheet items.
- Send turn and verify staged UI clears.
- Reload narrow viewport and verify composer/tray remains usable.

console errors checked:
- No page errors.
- Console contained Vite debug messages and the standard React DevTools informational message only.
- Metrics evidence: header selectors `0`; footer order `添加附件`, `运行模式`, `模型`, `发送`; desktop rail width `860`; composer width `860`; after send attachment cards `0`; narrow body scroll width `390` equals viewport width `390`.
- Review-fix metrics evidence: attachment cards `3`; image thumbnails `1`; structured errors include `folder.pdf: attachment must be a regular file` and `run.sh 文件类型不支持，未添加`; selected model value `custom::shared-model`; after-send cards `0`; narrow body scroll width `390` equals viewport width `390`; collapsed rail width `860`.
- Review-fix console evidence: Vite debug messages, React DevTools informational message, and one static 404 asset request only; no Vue runtime/page errors after completing the local QA stub.

**Findings**
- No actionable P0/P1/P2 findings remain.

**Required Fidelity Surfaces**
- Fonts and typography: Existing app font stack, weights, line heights, and small UI scale are preserved. Composer footer controls and attachment labels fit their containers without clipping in desktop and 390px narrow viewport.
- Spacing and layout rhythm: Conversation/thread/approval/composer share the same centered 860px rail. Expanded Browser Workspace still keeps the 40/60 split, while collapsed mode centers the rail instead of stretching full width.
- Colors and visual tokens: Existing dark tokens are reused through `var(--bg)`, `var(--bg2)`, `var(--bg3)`, `var(--border)`, `var(--text*)`, and `var(--orange)`. No new one-off palette or decorative gradients beyond the bottom dock fade.
- Image quality and asset fidelity: Image attachments render as actual thumbnails from safe preview URLs. Document and sheet attachments use Tabler icons, not custom SVG/CSS drawings. No absolute local file paths are rendered.
- Copy and content: Header keeps title/session/new-session status only. Composer footer shows attach, `auto`, combined `provider · model`, and send in the required order. Attachment cards show name, type/size, and remove.

**Comparison History**
- Iteration 1 finding: Original implementation had header mode/provider/model selectors, a disabled `+` placeholder, no attachment tray, and left-aligned/full-width composer behavior.
- Fix made: Split workbench into `AgentThread`, `AgentComposer`, and `AgentAttachmentTray`; moved mode/model controls to the composer footer; added safe DTO-based attachment preview state; set shared `.agent-conversation-rail` to 860px centered.
- Post-fix visual evidence: `.superpowers/sdd/task-10-render-collapsed.png`, `.superpowers/sdd/task-10-render-expanded.png`, `.superpowers/sdd/task-10-render-attachments.png`, `.superpowers/sdd/task-10-render-narrow.png`.
- Iteration 2 finding: Initial render QA automation saved screenshots but failed while writing metrics because a Node variable was referenced inside page context.
- Fix made: Re-ran QA with metrics collected in page context and merged in Node.
- Post-fix visual evidence: `.superpowers/sdd/task-10-render-console.json`.
- Iteration 3 finding: Independent review found real attachment picker/API behavior was not represented by the previous stub-only QA: selected files over 10 could be silently truncated, unsupported files could fall back to document cards, image thumbnails lacked a safe real preview path, and duplicate model IDs lost provider identity.
- Fix made: Added structured partial-success staging, safe image preview bytes through Main-controlled DTOs, renderer allowlisting/object URL previews, and provider+model combined identity.
- Post-fix visual evidence: `.superpowers/sdd/task-10-review-fix-render-attachments.png`, `.superpowers/sdd/task-10-review-fix-render-collapsed.png`, `.superpowers/sdd/task-10-review-fix-render-narrow.png`, `.superpowers/sdd/task-10-review-fix-render-console.json`.

**Follow-up Polish**
- P3: The fixture session strip currently shows compact session chips with similar `新会话` labels; this matches the existing session-strip contract but could be differentiated later if product copy changes.

final result: passed
