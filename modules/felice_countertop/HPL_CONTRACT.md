# FELICE HPL calculator 0.2.3 — implementation contract

Target: OpenCart 3.0.3.8-ce.1.1 + Prostore. Public route remains extension/module/felice_countertop. Standalone price calculator: no manager, contact gate, CRM, checkout or reservation. Only in-stock Arcobaleno/Eterno compact HPL 12 mm. Existing product cards supply full purchased-unit prices and stock.

Confirmed geometry: user dimensions are finished dimensions. Per-side allowance is 2 mm, so blank L/W = finished L/W + 4 mm. Kerf = 2 mm between blanks, counted once. Do not subtract a further sheet trim without an explicit rule. Each rectangular detail is processed on all four sides. Bill edge lengths from the blank perimeter, making the allowance visible in the estimate; default and rationale must be documented. This implements the user's request to include allowances in service estimates conservatively. Never also charge rough and clean work for the same perimeter.

Rates (RUB): rough 310/m, clean 520/m + top chamfer 250/m + bottom chamfer 250/m = 1020/m; sink cutout 2900 each; sink glue 4000 each (separate from cutout); hob groove 2900 each ONLY, no second hob cutout charge; finished euro joint 2800 each, finished 90-degree joint 1800 each. Holes diameter 3..10=200, 12..20=284, 25..60=480; reject missing bands. Additional optional services: groove/rebate 380/m, 45-degree end bevel 612/m, custom milling 1004/m, water grooves 2240/section. No standalone one-face chamfer option.

No fixed extra sheet for grain. Compare feasible layouts. Aligned mode means common grain axis on the assembled plan; try common horizontal/vertical axes and show arrows. Free mode allows 0/90 sheet rotations; final grain axis for each part is assembly angle minus its sheet rotation, modulo 180 degrees. Aligned feasible layouts seed free mode so free never costs more solely due to search. Matching direction does not promise continuity of veins/knots. No flips to the other sheet face.

## Browser/core interface

Global UMD FeliceHplCore, also require-able in Node. Public methods: preset(shape, dimensions), calculate(project, catalog, settings), validateProject(project), VERSION. Keep calculate deterministic, bounded and do not claim a globally proven minimum for heuristic output.

project = {shape:'straight'|'l'|'u'|'island'|'custom', parts:[{id, length, width, x, y, angle:0|90, quantity:1, finish:'clean'|'rough'}], jointType:'euro'|'right', jointCount:0, grainMode:'aligned'|'free', operations:{sinkCutouts:0,sinkGlue:0,hobGrooves:0,holes:[{kind:'tap'|'dispenser'|'other',diameter:35,count:1}],grooveMeters:0,bevelMeters:0,millingMeters:0,waterSections:0}}

preset accepts {a,b,c,depth,finish}; wall-outer L/U dimensions: L has a×depth plus (b-depth)×depth at 90deg. U has a×depth plus two arms (b-depth), (c-depth); no overlapping corner. Return full project with jointCount 0/1/2. Max 20 expanded parts, explicit validation.

catalog = {version:'0.2.0', currency:'RUB', products:[{id,name,manufacturer,decorKey,decorName,length,width,thickness:12,quantity,price,image,url,directional:true}], rates:{rough:310,clean:520,chamfer:250,sinkCutout:2900,sinkGlue:4000,hobGroove:2900,euroJoint:2800,rightJoint:1800,holeSmall:200,holeMedium:284,holeLarge:480,groove:380,bevel:612,milling:1004,water:2240}, settings:{kerf:2,allowance:2,maxParts:20}, warnings:[]}

calculate returns {ok,errors:[],warnings:[],parts:[expanded parts with blankLength/blankWidth],works:{lines:[{code,label,quantity,unit,rate,amount}],total,perimeterM}, options:[{id,decorKey,decorName,manufacturer,mode:'aligned'|'free',grainAxis:0|90|null,materialTotal,total,sheetCount,sheets:[{productId,name,length,width,price,placements:[{partId,x,y,width,height,rotated,grainAxis}]}],purchases:[{productId,name,quantity,unitPrice,amount}],wasteAreaMm2,searchLimited:true}],unavailable:[]}

Sort options by total, then sheetCount. Each decor/finish group may mix its compatible stocked formats, respecting quantities. Product groups must never mix manufacturers or distinct decor/finish variants. If grouping cannot be established reliably, keep SKU separate. No catalog price 0, missing dimensions, thin panels or out-of-stock products as purchasable results.

Frontend Twig receives bootstrap_json (JSON escaped for script use by PHP), catalog_url, heading_title, header/footer/column_left/column_right/content_top/content_bottom and version. Include scripts core.js then editor.js and combined catalog/view/javascript/felice_countertop/style.css through OpenCart document with media=all. Public JSON method catalog returns the above catalog. No inline event handlers. UI roots id felice-hpl. Persist only calculation input in localStorage, not trusted prices/stock.

## Approved category pilot (0.2.1)

Use the light FELICE navy/red design. The entry heading is “Рассчитайте столешницу HPL 12 мм”; do not list manufacturer names in the entry. Manufacturer filtering inside the calculator still uses the agreed catalog rules above.

Place the entry only in the resolved HPL category, below its heading/breadcrumbs and before filters/products. Open the quiz inline after the CTA, preserving the category URL and existing filter/product DOM. Load the catalog/calculation assets on first opening; collapse keeps the live editor and inputs for reopening. The module registers native OpenCart events, including when upgrading an existing installation. Remove module events on uninstall and when rolling files back to a version without the category integration. Do not edit the theme's global menu configuration.

Reuse existing Twig filenames so the 0.2.0 updater accepts the release. Helpers stay inside module-owned library/JavaScript directories. All shipped CSS uses the already allowed javascript/felice_countertop/style.css filename: native OpenCart 3 rejects catalog/view/stylesheet even though the old module updater accepted it. Do not delete historical server CSS during upgrades, so rollback can restore old controller references. The unchanged calculation engine may report core API version 0.2.0 while the module, catalog and package release are 0.2.3.

Admin must preserve old module configuration on install/update, merge new defaults; no destructive migration. Native product attributes/name dimensions may initialize available stock automatically; optional per-product dimension/decor/direction overrides can live in module settings without changing synced products. No per-product mandatory verification bureaucracy. Save only module-owned settings.

Updater: fixed module feed in S01nechnaya/felice-releases/main/latest-countertop.json. First install via ocmod.zip. Module-scoped updates with SHA256, compatibility/version checks, ZIP path/size protection, backup and rollback of only module files; keep tariffs/settings. Feed is a trusted HTTPS source, checksum is not a digital signature. No executing downloaded scripts. Endpoint uses admin permission and user_token and requires POST for mutations.

## Installer entry (0.2.3)

The requested entry point is the native admin marketplace/installer page, immediately after button-upload. Label it “Обновление через GitHub”, make its HPL module scope clear, and link directly to the existing settings page's felice-hpl-updates anchor. Reuse the current updater and permission checks. An unactivated module must show an unavailable GitHub control plus a clear link to the native module list; rendering the installer never activates modules, grants permissions, changes settings, or downloads updates.

Use a shared module-owned helper for the admin view/after event and a guarded OCMOD hook. Do not ship or replace native marketplace files. Both entry paths are idempotent and preserve the original upload button, history, form and handlers. The OCMOD uses the stable code felice_countertop_installer_entry and safely does nothing if the module helper was removed. Manual ZIP installation needs one native modification refresh; an update through the existing module settings repairs its events on the return visit. Rollback below 0.2.3 removes only the admin entry event; rollback below 0.2.1 also removes the category events. Failed rollback must retain existing hooks.
