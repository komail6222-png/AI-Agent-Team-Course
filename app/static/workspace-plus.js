/* Presentation translations, plan conversation and read-only version comparisons. */
(() => {
    'use strict';
    const get=id=>document.getElementById(id);
    const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
    const dictionary={
        'The workflow could not start. Please retry in a moment.':'تعذّر بدء المهمة. حاول مرة أخرى بعد قليل.',
        'Reviewed assumptions (JSON array)':'الافتراضات المراجعة (مصفوفة JSON)',
        'Resume frontend only':'استئناف الواجهة فقط',
        'Project summary':'ملخص المشروع',
        'Resume final guides only':'استئناف الأدلة النهائية فقط',
        'Finish guides from tested files':'إكمال الأدلة من الملفات المختبرة',
        'Quality verifies the tested files and prepares both guides without a model call.':'يتحقق وكيل الجودة من الملفات المختبرة ويُعدّ الدليلين بدون استدعاء النموذج.',
        'Final guides are pending':'الأدلة النهائية بانتظار الإكمال',
        'The build passed its checks. Finish the guides from the tested files.':'اجتاز البناء اختباراته. أكمل الأدلة من الملفات المختبرة.',
        'Go to guide recovery':'انتقل إلى استئناف الأدلة',
        'Tested source is preserved. This retries Quality documentation only, with at most two recoveries.':'تُعاد محاولة إعداد الأدلة فقط باستخدام الكود المختبر. الحد الأقصى محاولتان.',
        'Two documentation recoveries used; request a new plan version':'استُنفدت محاولتا استئناف الأدلة. تابع بإصدار جديد من الخطة.',
        'Quality requires human review of custom source/test/guide consistency. Tested source is retained; no final delivery was accepted.':'تحتاج نتائج مراجعة توافق الكود والاختبارات والأدلة إلى مراجعة بشرية. الكود المختبر محفوظ والتسليم النهائي معلّق.',
        'Backend checks passed':'نجحت اختبارات الخادم',
        'Backend repair returned byte-identical domain source after failed Quality tests; correct the reported behavior instead of repeating the previous file':'أعاد وكيل التطوير نفس كود الخادم بعد فشل الاختبار. راجع حالة الفشل لتحديد السلوك الذي يحتاج إصلاحًا.',
        'Failed API examples':'أمثلة اختبار الخادم التي فشلت',
        'Approved example':'مثال من الخطة المعتمدة',
        'Independent Quality example':'مثال من اختبار الجودة المستقل',
        'Request inputs':'مدخلات الطلب',
        'Expected value':'القيمة المتوقعة',
        'Actual value':'القيمة الفعلية',
        'Full test log':'سجل الاختبار الكامل',
        'Review the frontend error, then resume from the tested backend.':'راجع خطأ الواجهة، ثم استأنف من الخادم الذي اجتاز الاختبارات.',
        'Go to frontend recovery':'انتقل إلى استئناف الواجهة',
        'Resume frontend generation':'استئناف توليد الواجهة',
        'One retry reuses the tested backend and its tests. The new frontend still needs final checks and source review.':'تستخدم المحاولة المتاحة الخادم واختباراته من جديد. تمر الواجهة الجديدة بالفحوص النهائية ومراجعة المصدر.',
        'Mobile adaptation ZIP':'حزمة تكييف للجوال ZIP',
        'Saved API routes draft':'مسودة مسارات API المحفوظة','Saved acceptance examples draft':'مسودة أمثلة القبول المحفوظة',
        'Requirements, routes, then examples · experimental':'المتطلبات ثم المسارات ثم الأمثلة · تجريبي',
        'Route-bound Planning uses two additional model calls to constrain examples to declared API fields. All outputs require your approval.':'التخطيط المقيّد يستخدم استدعاءين إضافيين لربط الأمثلة بحقول API المحددة. جميع المخرجات تحتاج اعتمادك.',
        'Planning draft · incomplete':'مسودة Planning · غير مكتملة',
        'These internal checkpoints are saved for review. API design must finish before approval or coding.':'هذه المخرجات الداخلية محفوظة للمراجعة. يجب إكمال تصميم API قبل الاعتماد أو البرمجة.',
        'Saved requirements draft':'مسودة المتطلبات المحفوظة','Saved API design draft':'مسودة تصميم API المحفوظة',
        'Resume backend checks':'استئناف اختبارات الخادم',
        'Backend checks need your attention':'اختبارات الخادم تحتاج إلى مراجعتك',
        'Retry backend checks':'إعادة محاولة اختبارات الخادم',
        'Resume isolated checks':'استئناف الاختبارات المعزولة',
        'Retry sandbox checks':'إعادة محاولة اختبارات البيئة المعزولة',
        'Restore Docker, then retry the same backend checkpoint. Frontend generation continues only after backend checks pass and model allowance is available.':'استعد تشغيل Docker ثم أعد اختبار نقطة حفظ الخادم نفسها. يستمر توليد الواجهة بعد نجاح اختبارات الخادم وتوفر رصيد محاولات النموذج فقط.',
        'Backend recovery is unavailable. Review approvals, checkpoint integrity and repair usage; request a new plan when needed.':'استعادة الخادم غير متاحة. راجع الموافقات وسلامة نقطة الحفظ ومحاولات الإصلاح، واطلب خطة جديدة عند الحاجة.',
        'Restore Docker, then retry acceptance checks on the existing source checkpoint.':'استعد تشغيل Docker ثم أعد اختبارات القبول على نقطة حفظ المصدر الحالية.',
        'Restore Docker, then retry acceptance checks on the existing source checkpoint. Retesting needs no model calls; repairs and guides still require model allowance.':'استعد تشغيل Docker ثم أعد اختبارات القبول على نقطة حفظ المصدر الحالية. لا تحتاج إعادة الاختبار إلى استدعاء النموذج؛ تتطلب الإصلاحات والأدلة رصيد محاولات النموذج.',
        'Acceptance recovery is unavailable. Review approvals and restore the recorded source checkpoint.':'استعادة اختبارات القبول غير متاحة. راجع الموافقات واستعد نقطة حفظ المصدر المسجلة.',
        'Planning approach':'أسلوب التخطيط','Single proposal · existing':'خطة موحدة · المسار الحالي',
        'Requirements, then API · experimental':'المتطلبات ثم API · تجريبي',
        'Focused Planning uses one additional model call to design the API after the requirements. Both outputs still need your approval.':'التخطيط المركّز يستخدم استدعاءً إضافيًا لتصميم API بعد المتطلبات. كلا المخرجين يحتاج اعتمادك.',
        'Planning used separate requirements and API design stages. This is one agent; both outputs require approval.':'أنجز Planning المتطلبات وتصميم API في مرحلتين داخليتين. يظل وكيلًا واحدًا، والمخرجان يحتاجان الاعتماد.',
        'Edit API and acceptance examples':'تعديل API وأمثلة القبول',
        'Review your API and acceptance examples':'راجع API وأمثلة القبول',
        'Edit exact requirements, architecture and expected results. Saving creates a new version requiring both approvals. No AI call occurs.':'عدّل المتطلبات والتصميم والنتائج المتوقعة بدقة. الحفظ ينشئ إصدارًا جديدًا يحتاج اعتماد المرحلتين، دون استدعاء ذكاء اصطناعي.',
        'Review requirement text':'مراجعة نص المتطلبات','Requirement':'المتطلب','Acceptance criteria':'معايير القبول',
        'Full API contract JSON':'عقد API الكامل بصيغة JSON','Advanced API fields and routes':'حقول ومسارات API المتقدمة',
        'Review API draft':'مراجعة مسودة API','Save new API version':'حفظ إصدار API جديد',
        'Ordered acceptance examples':'أمثلة القبول بالترتيب',
        'Cases share state in this order. Check independent expected values, including invalid-input preservation.':'الحالات تشترك في البيانات بهذا الترتيب. راجع النتائج المتوقعة وحفظ البيانات عند الإدخال غير الصحيح.',
        'Request values (JSON strings)':'قيم الطلب (نصوص JSON)','Expected response (JSON)':'الاستجابة المتوقعة (JSON)',
        'Expected HTTP status':'رمز HTTP المتوقع',
        'Enter a valid API contract with two to eight ordered cases.':'أدخل عقد API صالحًا يتضمن من حالتين إلى ثماني حالات مرتبة.',
        'Enter valid JSON in request values and expected response.':'أدخل JSON صالحًا لقيم الطلب والاستجابة المتوقعة.',
        'Review the API draft to refresh its acceptance examples.':'راجع مسودة API لتحديث أمثلة القبول المعروضة.',
        'New API version saved. Review and approve both stages again.':'حُفظ إصدار API جديد. راجع واعتمد المرحلتين مجددًا.',
        'Approved API · backend first':'عقد API المعتمد · الخادم أولًا',
        'Review routes, field names and independent expected values before approval. Backend and browser evidence are separate.':'راجع المسارات وأسماء الحقول والنتائج المتوقعة المستقلة قبل الاعتماد. أدلة الخادم منفصلة عن أدلة المتصفح.',
        'Review ordered API acceptance cases':'مراجعة تسلسل حالات قبول API',
        'Backend API checks':'اختبارات API للخادم','Backend only · browser acceptance pending':'الخادم فقط · قبول المتصفح لم يُنفّذ بعد',
        'Backend and static source checks · browser acceptance pending':'اختبارات الخادم وفحص المصدر · قبول المتصفح لم يُنفّذ بعد',
        'Final acceptance checks pending':'اختبارات القبول النهائية معلّقة',
        'Backend evidence above is partial. Full build checks and browser review are still required.':'أدلة الخادم أعلاه جزئية. تبقى اختبارات البناء الكامل ومراجعة الواجهة مطلوبة.',
        'Try RatioLab · idea-to-code':'جرّب RatioLab · من الفكرة إلى الكود',
        'AI-authored web application · beta':'تطبيق ويب بكود يولّده الذكاء · تجريبي',
        'Idea-to-code beta':'من الفكرة إلى الكود · تجريبي',
        'Review source':'مراجعة المصدر','Inspect generated files':'فحص الملفات المولّدة',
        'Approve browser source':'اعتماد مصدر الواجهة','Review generated browser source':'راجع مصدر الواجهة المولّدة',
        'I reviewed the generated source and approve its browser assets for this isolated preview.':'راجعت المصدر المولّد وأوافق على تشغيل ملفات الواجهة في المعاينة المعزولة.',
        'Browser source reviewed for these exact file hashes.':'تمت مراجعة مصدر الواجهة لبصمات هذه الملفات تحديدًا.',
        'Passing backend tests do not verify every browser interaction. Inspect all source files before allowing this preview.':'نجاح اختبارات الخادم لا يثبت صحة كل تفاعل في المتصفح. افحص الملفات قبل السماح بالمعاينة.',
        'Tests passed. Inspect the exact files, then explicitly approve the browser source for this isolated preview.':'نجحت الاختبارات. افحص الملفات ثم اعتمد مصدر الواجهة صراحةً لهذه المعاينة المعزولة.',
        'Development writes domain.py and the HTML, CSS and JavaScript for this approved idea. Quality independently writes tests. The platform supplies the WSGI envelope; no store or collection contract is substituted.':'يكتب وكيل التطوير منطق الفكرة وواجهة HTML وCSS وJavaScript، وتكتب الجودة الاختبارات بصورة مستقلة. توفّر المنصة غلاف WSGI؛ ولا تستبدل فكرتك بقالب متجر أو سجلات.',
        'Idea-to-code beta: AI writes your domain logic and interface. About 8 model calls before repairs/retries; review the plan, passing tests and browser source. Local single-user prototypes; no accounts, real payments or external services.':'تجربة الفكرة إلى الكود: يولّد الذكاء منطق التطبيق وواجهته. نحو 8 استدعاءات قبل الإصلاح وإعادة المحاولة. راجع الخطة والاختبارات والمصدر. نماذج محلية لمستخدم واحد؛ دون حسابات أو دفع حقيقي أو خدمات خارجية.',
        'Review the generated browser source in Plan & approval before opening this custom website.':'راجع مصدر الواجهة في الخطة والاعتماد قبل فتح هذا الموقع.',
        'Try the domain-specific behavior in your approved plan. AI-authored Python runs in Docker; reviewed browser assets use the separate preview origin. One hour or 240 backend requests.':'جرّب سلوك الفكرة المعتمدة. يعمل كود Python داخل Docker وتعمل الواجهة المراجَعة على أصل معاينة منفصل. ساعة أو 240 طلب خادم.',
        'Requirement coverage':'تغطية المتطلبات','Requirement':'المتطلب','Page':'الصفحة','Behavior':'السلوك','Fields':'الحقول',
        'Architecture explanation':'شرح المعمارية والتصميم',
        'Requirement implementation map':'خريطة تنفيذ المتطلبات','Platform':'المنصة','Home':'الرئيسية',
        'Create / edit / delete':'إضافة / تعديل / حذف','Search':'البحث','Filter':'الفلترة','Sort':'الترتيب','CSV export':'تصدير CSV',
        'Persistence':'حفظ البيانات','Input validation':'التحقق من المدخلات','Related data':'البيانات المرتبطة',
        'Duplicate prevention':'منع التكرار','Page layout':'تخطيط الصفحة','Download ZIP':'تحميل ZIP',
        'Acceptance tests':'اختبارات القبول','Final guides':'الأدلة النهائية','Scope limits':'حدود النطاق','Needs clarification':'يحتاج توضيحًا',
        'Check where each requirement appears. Valid targets support review; acceptance tests run after approval.':'راجع موضع كل متطلب في التطبيق. الربط الصحيح يساعد المراجعة؛ تُشغّل اختبارات القبول بعد الموافقة.',
        'This earlier design has no detailed mapping. Its approved files are preserved.':'هذه النسخة السابقة لا تتضمن ربطًا تفصيليًا. ملفاتها المعتمدة محفوظة.',
        'Examples, not project limits':'أمثلة للتجربة وليست حدود المشروع',
        'Use your own idea. These examples only demonstrate different workflows.':'اكتب فكرتك الخاصة. الأمثلة توضح مسارات استخدام مختلفة فقط.',
        'Explore optional examples':'استعرض أمثلة اختيارية',
        'Main outcome':'النتيجة الأساسية',
        'e.g. your project name':'مثال: اسم مشروعك',
        'e.g. a community sharing useful resources':'مثال: مجتمع يتبادل موارد مفيدة',
        'What should someone be able to accomplish?':'ما الذي يستطيع المستخدم إنجازه؟',
        'What can people do? What must be prevented?':'ما الإجراءات المتاحة؟ وما الذي يجب منعه؟',
        'Add a name, audience, main outcome and important rules.':'أضف الاسم والجمهور والنتيجة المطلوبة والقواعد المهمة.',
        'Describe your idea in your own words. Planning proposes its pages, data and main workflow for your review. Features outside the supported prototype scope are identified before building.':'صف فكرتك بأسلوبك. يقترح التخطيط الصفحات والبيانات ومسار الاستخدام لمراجعتك، ويوضح الميزات التي تحتاج دعمًا إضافيًا قبل البناء.',
        'Describe the web application you imagine: who it helps, what people can do, and what a successful visit looks like. Planning will propose the pages and structure.':'صف تطبيق الويب الذي تتخيله: من يخدم؟ ماذا يمكن للمستخدم إنجازه؟ يقترح التخطيط الصفحات والبنية المناسبة.',
        'User experience':'تجربة المستخدم',
        'Record reviewed answers without AI':'توثيق الإجابات المراجعة دون استدعاء الذكاء',
        'Review unanswered questions':'مراجعة الأسئلة المتبقية',
        'Save reviewed answers':'حفظ الإجابات المراجعة',
        'These answers match the current requirements and design; I have reviewed both.':'هذه الإجابات مطابقة للمتطلبات والتصميم الحاليين وقد راجعتهما.',
        'Use this only when your answers already match the displayed requirements and design. Edit the plan first if an answer changes behavior. This records your review without asking AI and requires fresh approval.':'استخدم هذا المسار إذا كانت إجاباتك مطابقة للمتطلبات والتصميم المعروضين. عدّل الخطة أولًا إذا تغيّر سلوك التطبيق. تُوثّق المراجعة دون استدعاء الذكاء وتحتاج النسخة الجديدة موافقتك.',
        'Workspace':'مساحة العمل','New project':'مشروع جديد','＋ New project':'＋ مشروع جديد',
        'SOFTWARE WORKSPACE':'مساحة تطوير البرمجيات','YOUR WORKSPACE':'مساحة عملك','PROJECT LIBRARY':'مكتبة المشاريع',
        'In workspace':'المشاريع الحالية','Archived':'المؤرشفة','All types':'كل الأنواع','All statuses':'كل الحالات',
        'University project':'مشروع جامعي','System details':'تفاصيل النظام','Skip to workspace':'الانتقال لمساحة العمل',
        'YOUR THREE-AGENT SOFTWARE STUDIO':'استوديو تطوير البرمجيات بثلاثة وكلاء',
        'Your next idea.':'فكرتك القادمة.','A working prototype.':'تطبيق يمكنك تجربته.',
        'Plan it. Approve it. Build it.':'خطّط. راجع. ابنِ.',
        'Follow three agents from your first brief to tested files.':'تابع الوكلاء الثلاثة من فكرتك الأولى إلى الملفات المختبرة.',
        'Human-approved plans':'خطط تعتمدها أنت','Isolated execution':'تشغيل معزول','Downloadable source':'ملفات قابلة للتحميل',
        'Planning':'التخطيط','Development':'التطوير','Quality':'الجودة','Requirements & design':'المتطلبات والتصميم',
        'Code & bounded repairs':'البرمجة والإصلاحات المحدودة','Tests & documentation':'الاختبارات والأدلة',
        'START SOMETHING NEW':'ابدأ مشروعًا جديدًا','What would you like to build?':'ماذا تريد أن تبني؟',
        'Tell us who it is for and what it should do.':'صف من سيستخدمه وما الذي ينبغي أن يفعله.',
        'Start with an idea you can explore':'ابدأ بفكرة جاهزة للتجربة',
        'Choose a starting point, make it yours, then send it to Planning.':'اختر مثالًا وعدّله كما تريد، ثم أرسله لوكيل التخطيط.',
        'Study tasks':'مهام الدراسة','Game store':'متجر ألعاب','Appointment booking':'حجز مواعيد',
        'Project workspace':'إدارة المشاريع','Car wash':'مغسلة سيارات',
        'One collection · search & CSV':'سجلات · بحث وتصدير CSV','Products · cart & demo orders':'منتجات · سلة وطلبات تجريبية',
        'Services · agenda & bookings':'خدمات · مواعيد وحجوزات','Projects · task status board':'مشاريع · لوحة مهام',
        'Wash bays · booking & car status':'مسارات الغسيل · الحجز وحالة السيارة',
        'Need help describing it? Build a clear brief':'تحتاج مساعدة؟ رتّب فكرتك بأربع إجابات',
        'Four small answers give Planning a useful starting point.':'أربع إجابات قصيرة تساعد وكيل التخطيط على فهم فكرتك.',
        'App name':'اسم التطبيق','Who will use it?':'من سيستخدمه؟','Pages and records':'الصفحات والسجلات',
        'Actions and important rules':'الإجراءات والقواعد المهمة','Use this brief':'استخدم هذه الفكرة',
        'Software idea':'فكرة التطبيق','Include the main features and any limits.':'اذكر الوظائف الأساسية وأي حدود.',
        'Your draft stays on this browser.':'تُحفظ مسودتك في هذا المتصفح.',
        'Draft saved on this browser · clear it anytime':'المسودة محفوظة في المتصفح · يمكنك مسحها',
        'Your saved draft is ready to continue.':'مسودتك السابقة جاهزة للاستكمال.',
        'Brief sent to Planning.':'أُرسلت الفكرة إلى وكيل التخطيط.','Clear draft':'مسح المسودة',
        'Before you send':'قبل الإرسال','Who uses it?':'من يستخدمه؟','Which pages and data?':'ما الصفحات والبيانات؟','What rules must hold?':'ما القواعد المطلوبة؟',
        'Add at least 10 characters to start. Specific pages and rules help.':'اكتب عشرة أحرف على الأقل. تحديد الصفحات والقواعد يساعد على الفهم.',
        'Ready to send. Planning will clarify assumptions before you approve the design.':'جاهز للإرسال. سيراجع التخطيط الافتراضات قبل اعتماد التصميم.',
        'Prototype type':'نوع التطبيق','Command-line tool':'أداة سطر أوامر','Web application':'تطبيق ويب',
        'Web experience':'نوع تجربة الويب','General web application':'تطبيق ويب عام','Simple data application':'تطبيق بيانات بسيط','Interactive online store':'متجر إلكتروني تفاعلي','Store catalogue · reviewed before coding':'كتالوج المتجر · يُراجع قبل البرمجة','Inspect exact versioned catalogue':'عرض الكتالوج المحفوظ',
        'Create project':'إنشاء المشروع','Create project →':'إنشاء المشروع ←',
        'Tip: Ctrl / ⌘ + Enter sends your brief when you are ready.':'اختصار: Ctrl / ⌘ + Enter يرسل الفكرة عندما تكون جاهزًا.',
        'You approve the plan':'أنت تعتمد الخطة','Tests stay isolated':'الاختبارات معزولة','Results stay traceable':'النتائج قابلة للتتبع',
        'Code generation waits for explicit approval of the exact requirements and design.':'يبدأ البناء بعد موافقتك على النسخة المحددة من المتطلبات والتصميم.',
        'Review agent activity, repair attempts, test evidence, and generated files in one place.':'راجع نشاط الوكلاء والإصلاحات والاختبارات والملفات في مكان واحد.',
        'View original brief':'عرض الفكرة الأصلية','Manage project':'إدارة المشروع','View generated website':'عرض الموقع المولّد',
        'Download ZIP ↓':'تحميل الملفات ZIP ↓','Download partial ZIP ↓':'تحميل الملفات المتاحة ZIP ↓','ZIP not ready':'الملفات غير جاهزة',
        'Final guides need review':'الأدلة النهائية تحتاج مراجعة',
        'Run by the workspace Chromium runner.':'نفّذ الفحص مشغّل Chromium في مساحة العمل.',
        'Result submitted by an external test runner.':'سُجّلت النتيجة بواسطة أداة اختبار خارجية.',
        'Saved browser result; its runner was not recorded.':'نتيجة متصفح محفوظة دون تحديد أداة التنفيذ.',
        'Inspect the latest Quality review and the passing checks for this build.':'راجع أحدث تقرير للجودة والفحوص الناجحة لهذه النسخة.',
        'YOUR NEXT STEP':'خطوتك التالية','Your prototype is ready':'تطبيقك جاهز للتجربة',
        'Try the tested application or inspect the source and download the complete package.':'جرّب التطبيق المختبر أو راجع الملفات وحمّل الحزمة الكاملة.',
        'Try your application':'جرّب تطبيقك','Plan version':'نسخة الخطة','Plan & approval':'الخطة والموافقة',
        'Generated files':'الملفات المولّدة','Quality results':'نتائج الجودة','Activity':'النشاط','Web preview':'معاينة الويب',
        'Planning needs your answers':'التخطيط يحتاج إجاباتك',
        'Resolve these questions in the Planning conversation before approving or building.':'أجب عن هذه الأسئلة في محادثة التخطيط قبل الموافقة أو البناء.',
        'Requirements':'المتطلبات','Architecture & design':'المعمارية والتصميم','Assumptions & limitations':'الافتراضات والحدود',
        'Your approval checkpoint':'مرحلة موافقتك','Ready to build':'جاهز للبناء',
        'Approval is bound to this exact plan version. Requesting changes invalidates previous approval.':'تخص الموافقة هذه النسخة بالضبط. أي تعديل يستلزم موافقة جديدة.',
        'I approve the requirements and acceptance criteria.':'أوافق على المتطلبات ومعايير القبول.',
        'I approve the architecture and design.':'أوافق على المعمارية والتصميم.',
        'Approve this plan':'اعتماد هذه الخطة','Start development →':'بدء التطوير ←','Request a new plan version':'طلب تعديل على الخطة',
        'Send to Planning':'إرسال إلى التخطيط','Plan revision feedback':'تعليق لتعديل الخطة',
        'Inspect exact versioned contract':'عرض عقد التصميم المحفوظ','Edit application contract':'تعديل عقد التطبيق',
        'Application contract · reviewed before coding':'عقد التطبيق · يُراجع قبل البرمجة',
        'Select a file':'اختر ملفًا','Copy file':'نسخ الملف','Agent activity':'نشاط الوكلاء',
        'Your application, running':'تطبيقك أثناء التشغيل','Isolated web preview · available after passing checks':'معاينة معزولة · متاحة بعد نجاح الاختبارات',
        'Open web preview':'فتح المعاينة','Close preview':'إغلاق المعاينة','Open full website ↗':'فتح الموقع كاملًا ↗',
        'Try a screen size':'جرّب حجم الشاشة','Desktop':'كمبيوتر','Mobile':'جوال',
        'Desktop · fills the workspace.':'كمبيوتر · يملأ مساحة المعاينة.',
        'Desktop · fills the workspace. The same preview session stays open.':'كمبيوتر · نفس جلسة المعاينة تبقى مفتوحة.',
        'Mobile · up to 390px wide. The same preview session stays open.':'جوال · عرض حتى 390 بكسل، مع نفس الجلسة.',
        'A place to try what you built':'جرّب التطبيق الذي بنيته','Completed':'مكتمل','Awaiting approval':'بانتظار الموافقة',
        'Queued':'في الانتظار','Generating code':'بناء الملفات','Running checks':'تشغيل الاختبارات','Repairing defects':'إصلاح العيوب',
        'Writing guides':'إعداد الأدلة','Sandbox blocked':'التشغيل المعزول متعذر','Needs human review':'يحتاج مراجعة','Superseded':'نسخة سابقة',
        'ready':'جاهز','waiting':'بانتظار الدور','working':'قيد العمل','needs review':'يحتاج مراجعة',
        'Requirements and design':'المتطلبات والتصميم','Approved code and bounded repairs':'برمجة معتمدة وإصلاحات محدودة',
        'Docker checks and final guides':'اختبارات Docker والأدلة النهائية',
        'Talk to Planning':'تحدث مع التخطيط','Send message & revise':'إرسال الرسالة وتعديل الخطة',
        'Each message creates a new plan version. Review and approve both stages again before coding.':'كل رسالة تنشئ نسخة جديدة. راجع المتطلبات والتصميم واعتمدهما قبل البرمجة.',
        'Compare plan versions':'مقارنة نسخ الخطة','Compare':'مقارنة','Earlier version':'النسخة السابقة','Later version':'النسخة اللاحقة',
        'Added':'أُضيف','Removed':'حُذف','Changed':'تغيّر','No requirement changes':'لم تتغير المتطلبات',
        'Design changed':'تغيّر التصميم','Design unchanged':'التصميم دون تغيير','You':'أنت','Planning reply':'رد التخطيط',
        'Review before continuing':'راجع الخطة قبل المتابعة','Review plan':'مراجعة الخطة',
        'Read the recorded error and existing checkpoints. A changed plan needs fresh approval.':'راجع سبب التوقف ونتائج المراحل السابقة. أي تعديل على الخطة يتطلب موافقة جديدة.',
        'Development requires clarification before building':'يحتاج التطوير إلى توضيح قبل بدء البناء',
        'Local model attempt limit exhausted or disabled. Review LOCAL_CALL_LIMIT.':'نفد رصيد محاولات النموذج المحلي أو تم تعطيله. راجع إعداد حد المحاولات المحلية.',
        'The local experiment attempt limit is reached. Review the local ledger before adding a bounded batch. No cloud balance was consumed.':'بلغ النموذج المحلي الحد الأقصى للمحاولات. راجع سجل المحاولات قبل إضافة دفعة جديدة. رصيد الخدمة السحابية لم يتأثر.',
        'The requirement to design the application in Arabic from right to left is not supported by the current runtime capabilities.':'قالب تطبيق الويب العام يدعم النصوص العربية المخصصة، بينما عناصر التحكم الجاهزة بالإنجليزية ولا يوجد خيار لتخطيط الواجهة من اليمين إلى اليسار.',
        'Changed requirements':'المتطلبات التي تغيّرت','No open questions':'لا توجد أسئلة متبقية','Open questions':'الأسئلة المتبقية',
        'The catalogue needs at least four distinct priced products':'يجب أن يضم الكتالوج أربعة منتجات مختلفة على الأقل، مع سعر لكل منتج.',
        'invalid output':'رد النموذج غير صالح',
        'Provider returned invalid JSON or schema output. No output was accepted; request a revised plan.':'ردّ النموذج لم يطابق تنسيق البيانات المطلوب. لم تُعتمد الخطة. اطلب تعديلها.',
        'Validation review:':'سبب رفض الخطة:',
        'Every approved write action needs a real form with exact approved request names; IDs may differ from names':'نموذج الإدخال يحتاج زر إرسال حقيقيًا وحقولًا بأسماء مطابقة لعقد الخادم.',
        'Use the compiled request helpers instead of defining additional fetch calls':'استخدم دوال الطلب الجاهزة بدل إضافة اتصالات fetch منفصلة.',
        'Each POST route needs one uniquely matching form with an id attribute, controls whose name attributes are exactly the approved request names, and one submit button with an id attribute; use data-agent-route for ambiguous forms':'كل عملية تحتاج نموذجًا واحدًا يطابق حقولها وزر إرسال بمعرّف واضح. حدّد مسار كل نموذج إذا تشابهت الحقول.',
        'Give each form distinct accessible status/result IDs; use data-agent-status and data-agent-result when feedback regions are ambiguous':'حدّد لكل نموذج مكانًا واضحًا للحالة ومكانًا مختلفًا للنتيجة.',
        'Use a separate named form for each POST route':'استخدم نموذجًا بمعرّف مستقل لكل عملية إرسال.',
        'Rename form controls that shadow native browser form methods':'غيّر معرّفات الحقول التي تتعارض مع دوال النموذج في المتصفح.',
        'Use a native type=reset button for reset controls so compiled reset handling can clear feedback':'استخدم زر مسح من النوع reset لتفريغ الحقول ورسائل النتيجة تلقائيًا.',
        'Use the supplied bindAction functions; their form and request wiring is already compiled':'استخدم دوال bindAction الجاهزة لربط النموذج بالطلب.',
        'Call every supplied bindAction function with a render callback; never invent an action index':'اربط كل عملية بدالة bindAction المتاحة لها وحدّد طريقة عرض النتيجة.',
        'Custom source policy: static/index.html: Only static/app.js is permitted as the script entry point. No execution was allowed.':'وضع النموذج كود JavaScript داخل صفحة HTML. يجب وضعه في ملف الواجهة المنفصل. أوقف التحقق تشغيله.',
        'Do not define or overwrite reserved frontend helper names; call the supplied functions':'أعاد النموذج تعريف دوال الواجهة الجاهزة. المطلوب استخدام الدوال المتاحة مباشرة.',
        'JavaScript references an undeclared DOM ID':'كود الواجهة يحاول استخدام عنصر غير موجود في الصفحة.',
        'Local source did not match the single fenced-file protocol; no file accepted.':'رد النموذج لم يطابق صيغة تسليم الملف المطلوبة. تعذّر قبول الملف.',
        'Check the types and structure of the application design against the schema':'بيانات تصميم التطبيق لا تطابق البنية المطلوبة. التحقق ما حدّد الحقل المخالف.',
        'Trace fields must belong to their target collection':'أحد المتطلبات يشير إلى حقل غير موجود في الجدول المرتبط به.',
        'Edit last valid API plan':'تعديل آخر خطة API صالحة',
        'The disputed Quality expectation remains unresolved. Human review is required; independent tests remain unchanged.':'تعذّر حسم الاختلاف على النتيجة المتوقعة في اختبار الجودة. راجع نتيجة الاختبار. الاختبارات المستقلة محفوظة كما هي.',
        'Backend API tests did not pass within the shared repair/runtime limits; no frontend generation was allowed':'لم تجتز اختبارات الخادم التحقق ضمن محاولات الإصلاح المتاحة، فتوقف البناء قبل توليد الواجهة. راجع نتائج الجودة لمعرفة الاختبار الذي فشل.',
        'Domain reads an undeclared API request key; use only approved field names':'كود الخادم يحاول قراءة حقل إدخال غير معرّف في الخطة. يجب استخدام أسماء الحقول المعتمدة لكل مسار.',
        'Identical empty GET examples cannot expect different values without a successful POST between them; declare calculation inputs in the route request and supply them in each example':'الخطة تتوقع نتائج مختلفة من الطلب نفسه بلا مدخلات أو تغيير في البيانات. عرّف مدخلات الحساب في المسار وأضف قيمها لكل مثال.',
        'Partition every existing requirement ID exactly once between backend and browser targets':'تعذّر توزيع المتطلبات. حدّد لكل متطلب جهة واحدة: الخادم أو الواجهة.',
        'Requirement targets must contain every existing requirement ID and no extra IDs':'وزّع جميع المتطلبات الموجودة بين الخادم والواجهة دون إضافة معرّفات جديدة.',
        'At least one requirement must target the backend for an API design':'تصميم واجهة البرمجة يحتاج إلى متطلب واحد على الأقل ينفّذه الخادم.',
        'Cases must trace every backend requirement ID at least once':'أمثلة الاختبار لا تغطي جميع متطلبات الخادم. اربط كل متطلب بحالة واحدة على الأقل.',
        'Each API route needs at least one successful case':'أضف حالة اختبار ناجحة لكل مسار معرّف في الخطة.',
        'Include at least one invalid request case with a 4xx status':'أضف حالة اختبار بمدخلات غير صالحة ونتيجة رفض من فئة 4xx.',
        'Successful case contradicts approved request types or bounds':'مدخلات حالة ناجحة لا تطابق الأنواع أو الحدود المحددة في الخطة.',
        'Successful expected values contradict approved response types or bounds':'النتيجة المتوقعة لحالة ناجحة لا تطابق أنواع الاستجابة أو حدودها.',
        'Examples must cover backend IDs, successful routes, approved bounds/types and an invalid request':'تحقّق من تغطية أمثلة الاختبار لمتطلبات الخادم، ونجاح كل مسار ضمن الحدود المحددة، ورفض طلب غير صالح.',
        'Unique entity keys required':'كرر النموذج مفتاح جدول. كل جدول في التصميم يحتاج مفتاحًا فريدًا.',
        'Bounds apply to numeric fields':'الحد الأدنى والأقصى مخصّصان للحقول الرقمية.',
        "Approved cases passed; a blind Quality recomputation agreed with the implementation, so Quality corrected its own disputed expectation. Development source is unchanged.":"نجحت الحالات المعتمدة من الإنسان، وأعادت Quality الحساب دون رؤية النتائج فاتفقت مع الكود؛ لذلك صححت Quality توقعها الخاطئ. كود Development لم يتغير.",
        "Approved cases passed; a blind Quality recomputation confirmed the disputed expectation, so Development repairs the implementation.":"نجحت الحالات المعتمدة، وأكدت إعادة حساب Quality المستقلة القيمة المتوقعة؛ لذلك يصلح Development الكود.",
        "Approved cases passed, but Quality's expectation, its blind recomputation and the implementation all disagree. Human review is required; no repair was spent on the dispute.":"نجحت الحالات المعتمدة، لكن توقع Quality وإعادة حسابها والكود اختلفت كلها. يلزم قرار بشري، ولم تُستهلك محاولة إصلاح على هذا الخلاف.",
        "A blind Quality recomputation corrected some disputed Quality expectations and confirmed others; Development repairs the confirmed defects against the corrected oracle.":"صححت إعادة حساب Quality المستقلة بعض توقعاتها وأكدت أخرى؛ يصلح Development العيوب المؤكدة مقابل الاختبار المصحح.",
        "A blind Quality recomputation was unavailable; normal Development repair continues.":"تعذرت إعادة حساب Quality المستقلة؛ يستمر إصلاح Development المعتاد.",
        "Approved cases passed and Quality corrected its own disputed expectation, but no repair slot remained to re-run the backend checks. Review the evidence and build a fresh version.":"نجحت الحالات المعتمدة وصححت Quality توقعها، لكن لم تبقَ محاولة إصلاح لإعادة الفحص. راجع الأدلة وابنِ نسخة جديدة.",
        "Re-running backend checks with Quality's corrected expectation; Development source is unchanged.":"إعادة فحص الواجهة الخلفية بتوقع Quality المصحح؛ كود Development لم يتغير.",
        'Local model completion limit reached; narrow the prototype before retrying.':'بلغ رد النموذج المحلي الحد الأقصى للطول قبل أن يكتمل. اختصر نطاق النموذج الأولي ثم أعد المحاولة.',
        'Platform traces do not select entity fields':'ربط النموذج وظيفة عامة، مثل الصفحة الرئيسية، بحقول جدول. هذا النوع من الربط يتطلب ترك الحقول فارغة.',
        'Case references an unknown route or non-backend requirement':'تشير حالة اختبار إلى مسار غير معرّف أو إلى متطلب يخص واجهة المتصفح.',
        'Successful case uses unknown request fields: values must use only names in that exact endpoint request; a GET state endpoint with request=[] needs values={}':'حالة اختبار ناجحة أرسلت حقولًا غير معرّفة لهذا المسار. طلب القراءة بلا مدخلات يحتاج حالة اختبار بلا مدخلات.',
        'Case route must match a declared endpoint exactly: copy both method and path from endpoints into cases':'طريقة الطلب ومساره في حالة الاختبار لازم يطابقان مسارًا معرّفًا في الخطة.',
        'Case requirement_ids must come only from backend_requirement_ids; keep browser requirements in browser_requirement_ids':'حالات اختبار API ترتبط بمتطلبات الخادم فقط. متطلبات واجهة المتصفح لها قائمة منفصلة.',
        'Duplicate API route: declare each method/path pair once in endpoints; put repeated calls only in cases':'تكرر تعريف مسار API بنفس طريقة الطلب. عرّف كل زوج من الطريقة والمسار مرة واحدة في endpoints، وضع الطلبات المتكررة في حالات الاختبار cases.',
        'Local AI runs on your computer. Cloud AI sends prompts to an external provider over the internet and may be billed. Paid cloud requests remain paused.':'الذكاء المحلي يعمل على جهازك. الذكاء السحابي يرسل الطلبات لمزود خارجي عبر الإنترنت وقد يكون مدفوعًا. الطلبات السحابية المدفوعة متوقفة.',
        'Waiting for the current stage to finish.':'انتظر حتى تكتمل المرحلة الحالية.',
        'Describe what should change or clarify your requirements…':'صف التعديل المطلوب أو أجب عن أسئلة التخطيط…',
        'Search projects…':'ابحث في المشاريع…','Display name':'اسم العرض','Save name':'حفظ الاسم','Close':'إغلاق','Cancel':'إلغاء',
        'e.g. ShineFlow':'مثال: ShineFlow','e.g. the car-wash receptionist':'مثال: موظف استقبال المغسلة',
        'e.g. Services, Wash Bays, Bookings':'مثال: الخدمات ومسارات الغسيل والحجوزات',
        'General application: AI selects pages, typed data, relationships, layouts and validation rules for your idea. Interactive JavaScript/Python runtime; up to four collections. Unsupported requirements need review.':'تطبيق عام: يختار الذكاء الصفحات والبيانات والعلاقات والقواعد المناسبة لفكرتك، حتى أربعة أنواع سجلات. تُراجع المتطلبات غير المدعومة قبل البناء.',
        'Interactive store: product cards, filters, cart, favourites and demo checkout. AI-selected specification plus a reviewed JavaScript/Python scaffold; no real payment.':'متجر تفاعلي: بطاقات منتجات وفلاتر وسلة ومفضلة وطلبات تجريبية، دون دفع حقيقي.',
        'Guided web mode: one collection with CRUD, filters and CSV, built with an AI-selected blueprint and reviewed scaffold.':'تطبيق بيانات بسيط: نوع سجلات واحد مع إضافة وتعديل وحذف وفلاتر وتصدير CSV.',
        'Offline demo: submit the same brief as a new project to explore another workflow.':'في التجربة المحلية، أرسل نفس النص كمشروع جديد لتجربة فكرة مختلفة.',
        'Repeated briefs explore different offline examples. A real AI provider interprets your specific idea.':'المحاكاة تعرض أمثلة مختلفة عند تكرار الطلب ولا تفسّر الأفكار الجديدة.',
        'This helper arranges your words. Planning reviews the requirements after you create the project.':'يرتب هذا المساعد كلماتك. يراجع وكيل التخطيط المتطلبات بعد إنشاء المشروع.',
        'Human approved':'معتمد منك','Review required':'يحتاج مراجعة','Working…':'جارٍ العمل…',
        'Your plan is approved':'خطتك معتمدة','Review your plan':'راجع خطتك',
        'Read the requirements and design, then approve both or request changes.':'اقرأ المتطلبات والتصميم، ثم اعتمدهما أو اطلب التعديل.',
        'Your brief is with Planning':'فكرتك لدى التخطيط','Development is building':'التطوير يبني التطبيق',
        'Quality is checking your files':'الجودة تختبر الملفات','Quality is preparing delivery':'الجودة تجهز التسليم',
        'Preparing your plan':'إعداد الخطة','Planning your prototype':'تخطيط تطبيقك',
        'Requirements and a separate design are being prepared. You will review both before coding.':'يجري إعداد المتطلبات والتصميم. ستراجعهما قبل البرمجة.',
        'No files generated yet.':'لم تُبنَ الملفات بعد.',
        'General application selected. Review your brief, then create the project.':'اختير التطبيق العام. راجع فكرتك، ثم أنشئ المشروع.',
        'Generated files will appear after you approve the plan and start the build.':'تظهر الملفات بعد اعتماد الخطة وبدء البناء.',
        'System design':'تصميم النظام',
        'Python runs in restricted Docker. Reviewed interactive storefront assets use a separate browser origin.':'يعمل كود Python داخل Docker معزول. تعرض الأصول التفاعلية المراجعة على أصل منفصل في المتصفح.',
        'Organize project':'تنظيم المشروع','Archive project':'أرشفة المشروع','Restore project':'استرجاع المشروع',
        'Delete project':'حذف المشروع',
        'Wait for the active workflow to finish before deleting this project':'انتظر اكتمال المرحلة الحالية قبل حذف المشروع.',
        'Project was removed from the workspace, but file cleanup failed. Retry deletion.':'أزيل المشروع من القائمة وتعذّر حذف بعض ملفاته.',
        'Previous version · read-only':'نسخة سابقة · للقراءة فقط','Return to current version':'العودة للنسخة الحالية',
        'Planning · Development · Quality':'التخطيط · التطوير · الجودة',
        'Planning is preparing structured requirements and a separate design. No code is being generated.':'يجهز التخطيط متطلبات منظمة وتصميمًا مستقلًا. لم يبدأ بناء الملفات.',
        'Planning needs attention':'التخطيط يحتاج مراجعة','Plan':'الخطة','Approval':'الموافقة','Delivery':'التسليم',
        'Edit requirements directly':'تعديل المتطلبات مباشرة','Requirement description':'وصف المتطلب',
        'Acceptance criteria':'معايير القبول','Save new requirements version':'حفظ نسخة المتطلبات الجديدة',
        'Keep IDs and design unchanged. Saving requires fresh approval; no model request is sent.':'تبقى المعرّفات والتصميم كما هما. الحفظ يحتاج موافقة جديدة ولا يرسل طلبًا للنموذج.',
        'Refresh current plan':'تحديث الخطة الحالية','Current plan refreshed. Review before acting again.':'تم تحديث الخطة الحالية. راجعها قبل أي إجراء جديد.',
        'Current plan refreshed. Keep your draft here, or close this dialog to review the current plan.':'تم تحديث الخطة الحالية. احتفظ بمسودتك هنا، أو أغلق النافذة لمراجعة الخطة الحالية.',
        'Saved revision feedback':'مسودة ملاحظات محفوظة','Review this draft against the current plan before sending new feedback.':'راجع المسودة مع الخطة الحالية قبل إرسال ملاحظات جديدة.',
        'Select the questions you can answer now. Unselected questions stay unresolved.':'اختر الأسئلة التي تستطيع الإجابة عنها الآن. تبقى الأسئلة الأخرى معلقة.',
        'Answer this question':'الإجابة عن هذا السؤال','Edit the requirements or design to resolve this finding first.':'عدّل المتطلبات أو التصميم لحل هذه الملاحظة أولًا.',
        'Reviewed answer':'الإجابة المراجعة',
        'Recorded artifact references':'مراجع الملفات المسجلة','Requirement link: unmapped':'ارتباط المتطلب: غير محدد',
        'No recorded artifact manifest in this legacy evidence.':'لا توجد قائمة ملفات مسجلة في هذا الدليل القديم.',
        'CRITICAL':'حرج','HIGH':'عالٍ','LOW':'منخفض','MEDIUM':'متوسط','INFO':'معلومة','UNKNOWN':'غير معروف',
        'PASSED':'ناجح','FAILED':'فاشل','BLOCKED':'متعذر','Executed':'تم التنفيذ','Not executed':'لم يُنفذ',
        'partial':'جزئي','awaiting approval':'بانتظار الموافقة','needs review':'يحتاج مراجعة','ready':'جاهز','waiting':'بانتظار العمل','working':'قيد العمل'
    };
    const reverse=Object.fromEntries(Object.entries(dictionary).map(([english,arabic])=>[arabic,english]));
    let language='en';try{language=localStorage.getItem('agent-team-language')==='ar'?'ar':'en';}catch{}
    const t=text=>language==='ar'?(dictionary[text]||text):text;
    const toggle=make('button','العربية','secondary compact');toggle.id='language-toggle';toggle.type='button';
    document.querySelector('.environment').prepend(toggle);
    const originals=new WeakMap();
    const excluded='#project-title,#project-idea,#file-content,#run-alert,#error,[data-raw-diagnostic],.project-link span,.requirement bdi,.plan-summary,.design-copy,.assumptions,.contract-page,.contract-json,.clarification-questions,.clarification-answer-label,.conversation-message,.diff-content,.coverage-source,.finding-message,.artifact-path,.artifact-hash,.action-error-message,.quality-metadata';
    function localized(text){
        const trimmed=text.trim();let result=t(trimmed);
        const unsupportedDesign=language==='ar'&&trimmed.match(/^Application design review failed: Unsupported approved requirements require human review: (REQ-\d+(?:, REQ-\d+)*)\. Revise the plan before approval\.$/);
        if(unsupportedDesign){
            result='أوقفت مراجعة التصميم اعتماد الخطة لأن النموذج صنّف هذه المتطلبات على أنها غير مدعومة في القالب: '+unsupportedDesign[1]+'. راجعها قبل اعتماد الخطة.';
        }
        const invalidPlan='Provider returned invalid JSON or schema output. No output was accepted; request a revised plan.';
        const validationPrefix=invalidPlan+' Validation review: ';
        if(language==='ar'&&trimmed.startsWith(validationPrefix)){
            const detail=trimmed.slice(validationPrefix.length);
            const duplicateRoute='Duplicate API route: declare each method/path pair once in endpoints; put repeated calls only in cases';
            const bounds='Bounds apply to numeric fields';
            const boundsAdvice=bounds+'. Omit minimum and maximum on string, boolean, object and array fields; keep real numeric limits on number or integer fields.';
            result=t(invalidPlan)+' '+t('Validation review:')+' '+detail
                .replace(duplicateRoute,t(duplicateRoute))
                .replace(boundsAdvice,t(bounds))
                .replace(bounds,t(bounds));
            for(const finding of [
                'Check the types and structure of the application design against the schema',
                'Trace fields must belong to their target collection',
                'Identical empty GET examples cannot expect different values without a successful POST between them; declare calculation inputs in the route request and supply them in each example',
                'Partition every existing requirement ID exactly once between backend and browser targets',
                'Requirement targets must contain every existing requirement ID and no extra IDs',
                'At least one requirement must target the backend for an API design',
                'Cases must trace every backend requirement ID at least once',
                'Each API route needs at least one successful case',
                'Include at least one invalid request case with a 4xx status',
                'Successful case contradicts approved request types or bounds',
                'Successful expected values contradict approved response types or bounds',
                'Examples must cover backend IDs, successful routes, approved bounds/types and an invalid request',
                'Unique entity keys required',
                'Platform traces do not select entity fields',
                'Successful case uses unknown request fields: values must use only names in that exact endpoint request; a GET state endpoint with request=[] needs values={}',
                'Case references an unknown route or non-backend requirement',
                'Case route must match a declared endpoint exactly: copy both method and path from endpoints into cases',
                'Case requirement_ids must come only from backend_requirement_ids; keep browser requirements in browser_requirement_ids'
            ]) result=result.replace(finding,t(finding));
        }
        const catalogueError=language==='ar'&&trimmed.match(/^Planning could not propose a valid store catalogue \((.*)\)\. Request a revision describing the products you sell\.$/);
        if(catalogueError){
            result='تعذّر على التخطيط إعداد كتالوج صالح للمتجر. '+t(catalogueError[1])+' اطلب تعديل الخطة واذكر المنتجات التي تبيعها.';
        }
        const blockerPrefix='Development requires clarification before building: ';
        if(language==='ar'&&trimmed.startsWith(blockerPrefix)){
            const detail=trimmed.slice(blockerPrefix.length);
            result=t(blockerPrefix.slice(0,-2))+' — '+t(detail);
        }
        if(language==='ar')result=result.replace(/^Version (\d+)(?: · (.+))?$/,(_,v,state)=>'النسخة '+v+(state?' · '+t(state):''));
        if(language==='ar')result=result.replace(/^Local · (.+)$/,'محلي · $1').replace(/^Configured · (.+)$/,'مهيأ · $1').replace(/^(REQ-\d+) · (Added|Removed|Changed)$/,(_,id,kind)=>id+' · '+t(kind));
        if(language==='ar')result=result.replace(/^(\d+) · (Plan|Approval|Development|Quality|Delivery)$/,(_,n,stage)=>n+' · '+t(stage));
        if(language==='ar')result=result.replace(/^Saved revision draft from version (\d+)$/,(_,version)=>'مسودة تعديل محفوظة من النسخة '+version);
        if(language==='ar')result=result.replace(/^(Executed|Not executed) · /,(_,status)=>t(status)+' · ');
        return text.replace(trimmed,result);
    }
    function translate(){
        document.documentElement.lang=language;document.documentElement.dir=language==='ar'?'rtl':'ltr';
        const nextLabel=language==='ar'?'English':'العربية';if(toggle.textContent!==nextLabel)toggle.textContent=nextLabel;toggle.setAttribute('aria-label',language==='ar'?'Switch to English':'التبديل إلى العربية');
        const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()){
            const node=walker.currentNode,parent=node.parentElement;
            if(!parent||parent.closest(excluded)||parent.closest('script,style,pre,code,textarea')||parent===toggle)continue;
            const last=originals.get(node),current=node.nodeValue;
            const source=last&&current===last.rendered?last.source:(reverse[current.trim()]?current.replace(current.trim(),reverse[current.trim()]):current);
            const rendered=localized(source);originals.set(node,{source,rendered});if(current!==rendered)node.nodeValue=rendered;
        }
        document.querySelectorAll('[placeholder],[aria-label]').forEach(element=>{
            if(element===toggle)return;
            for(const attr of ['placeholder','aria-label'])if(element.hasAttribute(attr)){
                const key='data-original-'+attr;if(!element.hasAttribute(key))element.setAttribute(key,element.getAttribute(attr));
                const value=t(element.getAttribute(key));if(element.getAttribute(attr)!==value)element.setAttribute(attr,value);
            }
        });
        document.querySelectorAll('.project-link span,#project-title,#project-idea,.plan-summary,.conversation-message,.diff-content,.clarification-questions').forEach(element=>{element.dir='auto';});
    }
    let queued=false;
    const observer=new MutationObserver(()=>{if(!queued){queued=true;queueMicrotask(()=>{queued=false;translate();});}});
    observer.observe(document.body,{childList:true,subtree:true,characterData:true});
    toggle.onclick=()=>{language=language==='en'?'ar':'en';try{localStorage.setItem('agent-team-language',language);}catch{}translate();};
    const cloud=make('p','Local AI runs on your computer. Cloud AI sends prompts to an external provider over the internet and may be billed. Paid cloud requests remain paused.','cloud-explanation');
    get('system-details').append(cloud);
    let project=null,lastKey='',chatBusy=false;
    const drafts=new Map();
    async function read(url){const r=await fetch(url,{signal:AbortSignal.timeout(30000)});const value=await r.json();if(!r.ok)throw Error(value.detail||'Could not read this version.');return value;}
    function showProject(p){
        project=p;
        const key=p.id+':'+p.run_id+':'+p.state+':'+p.plan_digest;
        if(lastKey===key&&get('planning-conversation'))return;lastKey=key;
        get('planning-conversation')?.remove();get('version-comparison')?.remove();
        const chat=make('section',undefined,'card planning-conversation');chat.id='planning-conversation';
        chat.append(make('h2','Talk to Planning'),make('p','Each message creates a new plan version. Review and approve both stages again before coding.','muted small'));
        const saved=savedRevisionDraft(p,drafts);if(saved)chat.append(saved);
        const messages=make('div',undefined,'conversation-history');
        (p.conversation||[]).slice(-4).forEach(turn=>{
            if(turn.message){const bubble=make('div',undefined,'chat-message user');bubble.append(make('small','You'),make('p',turn.message,'conversation-message'));messages.append(bubble);}
            if(turn.reply||turn.changes){
                const bubble=make('div',undefined,'chat-message assistant');
                bubble.append(make('small','Planning reply'));
                if(turn.changes){
                    const {requirements,design,questions}=turn.changes;
                    bubble.append(make('p','Version '+turn.version));
                    if(requirements.length){
                        const ids=make('bdi',requirements.join(', '));
                        const changed=make('p');changed.append(make('strong','Changed requirements'),' ',ids);bubble.append(changed);
                    }else bubble.append(make('p','No requirement changes'));
                    bubble.append(make('p',design?'Design changed':'Design unchanged'));
                    bubble.append(make('p',questions.length?'Open questions':'No open questions'));
                    if(questions.length){
                        const list=make('ul',undefined,'clarification-questions');
                        for(const question of questions)list.append(make('li',question));
                        bubble.append(list);
                    }
                }else bubble.append(make('p',turn.reply,'conversation-message'));
                messages.append(bubble);
            }
        });chat.append(messages);
        const label=make('label','Plan revision feedback'),input=make('textarea');input.id='planning-message';input.maxLength=3000;input.rows=3;input.placeholder='Describe what should change or clarify your requirements…';input.dir='auto';label.htmlFor=input.id;
        const draftKey=p.id+':'+p.plan_version;input.value=drafts.get(draftKey)||'';input.oninput=()=>drafts.set(draftKey,input.value);
        const send=make('button','Send message & revise','primary');send.id='send-planning-message';send.type='button';
        const unavailable=!p.is_current||p.archived||['planning','queued','generating','repairing','testing','documenting'].includes(p.project_state);
        send.disabled=unavailable;input.disabled=unavailable;
        if(unavailable)chat.append(make('p','Waiting for the current stage to finish.','muted small'));
        const status=make('p','', 'composer-error');status.id='planning-message-status';status.hidden=true;status.setAttribute('role','alert');
        send.onclick=async()=>{
            if(chatBusy)return;
            if(input.value.trim().length<5){status.textContent=language==='ar'?'اكتب رسالة من خمسة أحرف على الأقل.':'Write at least five characters.';status.hidden=false;return;}
            chatBusy=true;send.disabled=true;status.hidden=true;error('');
            try{
                await ensureProviderReady();
                await api('/api/projects/'+p.id+'/revise',{version:p.plan_version,feedback:input.value.trim()});
                drafts.delete(draftKey);approvalDrafts.clear();await refresh(true);
            }catch(failure){actionError(failure,send);send.disabled=unavailable;}
            finally{chatBusy=false;}
        };
        chat.append(label,input,status,send);get('plan-content').prepend(chat);
        if(p.plan&&p.web_profile==='application'&&!unavailable){
            const edit=make('button','Edit requirements directly','secondary');edit.type='button';edit.id='edit-requirements';
            edit.onclick=()=>{
                get('requirements-dialog')?.remove();const dialog=make('dialog',undefined,'manage-dialog requirements-dialog');dialog.id='requirements-dialog';
                const form=make('form'),heading=make('h2','Edit requirements directly');heading.id='requirements-dialog-title';dialog.setAttribute('aria-labelledby',heading.id);form.append(heading,make('p','Keep IDs and design unchanged. Saving requires fresh approval; no model request is sent.','muted small'));
                const inputs=p.plan.requirements.map(requirement=>{
                    const fieldset=make('fieldset');fieldset.append(make('legend',requirement.id));const values={id:requirement.id};
                    for(const [key,title] of [['description','Requirement description'],['acceptance','Acceptance criteria']]){
                        const label=make('label',title),input=make('textarea');input.name=requirement.id+'-'+key;input.rows=3;input.required=true;input.minLength=5;input.maxLength=2000;input.value=requirement[key];input.dir='auto';label.append(input);fieldset.append(label);values[key]=input;
                    }form.append(fieldset);return values;
                });
                const assumptionLabel=make('label','Assumptions & limitations'),assumptions=make('textarea');assumptions.id='requirements-assumptions';assumptions.rows=5;assumptions.dir='auto';assumptions.value=p.plan.assumptions.join('\n');assumptionLabel.htmlFor=assumptions.id;assumptionLabel.append(assumptions);form.append(assumptionLabel);
                const message=make('p','', 'composer-error');message.hidden=true;message.id='requirements-edit-error';message.setAttribute('role','alert');
                const buttons=make('div',undefined,'manage-actions'),save=make('button','Save new requirements version','primary'),cancel=make('button','Cancel','secondary');save.type='submit';save.id='save-requirements';cancel.type='button';cancel.onclick=()=>dialog.close();buttons.append(save,cancel);form.append(message,buttons);dialog.append(form);document.body.append(dialog);
                form.onsubmit=async event=>{
                    event.preventDefault();save.disabled=true;message.hidden=true;error('');
                    try{await api('/api/projects/'+p.id+'/revise-requirements',{version:p.plan_version,requirements:inputs.map(item=>({id:item.id,description:item.description.value.trim(),acceptance:item.acceptance.value.trim()})),assumptions:assumptions.value.split('\n').map(value=>value.trim()).filter(Boolean)});dialog.close();approvalDrafts.clear();await refresh(true);}
                    catch(failure){actionError(failure,save);}finally{save.disabled=false;}
                };dialog.showModal();translate();
            };chat.append(edit);
        }
        if(p.runs.length<2){translate();return;}
        const panel=make('details',undefined,'card version-comparison');panel.id='version-comparison';panel.append(make('summary','Compare plan versions'));
        const controls=make('div',undefined,'compare-controls');
        const older=make('select'),newer=make('select');older.id='compare-older';newer.id='compare-newer';
        for(const run of p.runs){older.append(new Option('Version '+run.version,run.id));newer.append(new Option('Version '+run.version,run.id));}
        older.value=p.runs.at(-2).id;newer.value=p.runs.at(-1).id;
        for(const [select,title] of [[older,'Earlier version'],[newer,'Later version']]){const label=make('label',title);label.append(select);controls.append(label);}
        const compare=make('button','Compare','secondary');compare.type='button';compare.id='compare-versions';controls.append(compare);panel.append(controls);
        const results=make('div',undefined,'compare-results');results.id='compare-results';results.setAttribute('aria-live','polite');panel.append(results);
        compare.onclick=async()=>{
            compare.disabled=true;results.replaceChildren();
            try{
                const [a,b]=await Promise.all([read('/api/projects/'+p.id+'?run_id='+encodeURIComponent(older.value)),read('/api/projects/'+p.id+'?run_id='+encodeURIComponent(newer.value))]);
                if(!a.plan||!b.plan)throw Error(language==='ar'?'إحدى النسختين ليس لديها خطة مقبولة بعد.':'One version has no accepted plan yet.');
                const previous=new Map(a.plan.requirements.map(r=>[r.id,r])),next=new Map(b.plan.requirements.map(r=>[r.id,r]));let count=0;
                for(const id of new Set([...previous.keys(),...next.keys()])){
                    const old=previous.get(id),fresh=next.get(id);
                    const kind=!old?'Added':!fresh?'Removed':JSON.stringify(old)!==JSON.stringify(fresh)?'Changed':null;
                    if(!kind)continue;count++;
                    const row=make('article',undefined,'requirement-diff');row.append(make('h3',id+' · '+kind));
                    if(old)row.append(make('p',old.description+'\n'+old.acceptance,'diff-content before'));
                    if(fresh)row.append(make('p',fresh.description+'\n'+fresh.acceptance,'diff-content after'));results.append(row);
                }
                if(!count)results.append(make('p','No requirement changes'));
                results.append(make('strong',a.plan.design===b.plan.design?'Design unchanged':'Design changed'));
                if(a.plan.design!==b.plan.design){const details=make('details');details.append(make('summary','Architecture & design'),make('pre',a.plan.design,'diff-content before'),make('pre',b.plan.design,'diff-content after'));results.append(details);}
            }catch(error){results.append(make('p',error.message,'composer-error'));}finally{compare.disabled=false;translate();}
        };
        get('plan-content').prepend(panel);translate();
    }
    document.addEventListener('studio-project',event=>showProject(event.detail));
    if(typeof snapshot!=='undefined'&&snapshot)showProject(snapshot);
    translate();
})();
