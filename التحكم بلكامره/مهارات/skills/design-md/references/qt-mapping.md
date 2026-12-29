# ترجمة رموز DESIGN.md إلى PySide6 / Qt

مرجع XEQUIRED عند استخدام مهارة `design-md` لبناء واجهة Python (PySide6).
المثال مبني على نظام Linear (`linear-design-md.md`) — استبدل القيم برموز النظام المختار.

## 1) متغيرات الألوان من قسم `colors`

| الدور في النظام | Linear | الاستخدام في Qt |
|---|---|---|
| `canvas` | `#010102` | خلفية النافذة الرئيسية |
| `surface-1` | `#0f1011` | خلفية البطاقات/اللوحات وحقول الإدخال |
| `surface-2` | `#141516` | عناصر تفاعلية (أزرار ثانوية) |
| `surface-3` | `#18191a` | Hover للعناصر |
| `hairline` | `#23252a` | حدود البطاقات والحقول (1px) |
| `hairline-strong` | `#34343a` | حدود عند التركيز/التفعيل |
| `ink` | `#f7f8f8` | النص الأساسي |
| `ink-muted` | `#d0d6e0` | نص ثانوي |
| `ink-subtle` | `#8a8f98` | تلميحات وعناوين فرعية |
| `ink-tertiary` | `#62666d` | نص معطّل/خافت |
| `primary` | `#5e6ad2` | اللون المميز الوحيد: زر أساسي + الحالة النشطة |
| `primary-hover` | `#828fff` | Hover للزر الأساسي |
| `semantic-success` | `#27a644` | حالة متصل/OK فقط |

## 2) قالب Stylesheet جاهز (انسخه وعدّل القيم)

```python
STYLESHEET = """
QWidget { background-color:#010102; color:#f7f8f8;
          font-family:"Inter","Segoe UI",Tahoma,sans-serif; font-size:14px; }
QMainWindow { background-color:#010102; }
QFrame[class="card"] { background-color:#0f1011; border:1px solid #23252a; border-radius:12px; }
QLabel[class="title"] { font-size:19px; font-weight:600; color:#f7f8f8; }
QLabel[class="section"] { font-size:13px; font-weight:600; color:#d0d6e0; }
QLabel[class="hint"] { color:#8a8f98; font-size:12px; }
QLabel[class="mono"] { font-family:"Consolas",monospace; color:#d0d6e0; }
QPushButton { background-color:#141516; border:1px solid #23252a; border-radius:8px;
              padding:7px 12px; font-weight:500; min-height:34px; }
QPushButton:hover { background-color:#18191a; border-color:#34343a; }
QPushButton:pressed { background-color:#1b1c1f; }
QPushButton:disabled { color:#62666d; background-color:#0f1011; border-color:#1b1c20; }
QPushButton[class="primary"] { background-color:#5e6ad2; border-color:#5e6ad2; color:#fff; }
QPushButton[class="primary"]:hover { background-color:#828fff; border-color:#828fff; }
QPushButton[class="danger"] { background-color:#3a1414; border-color:#7a2b2b; color:#ff9c9c; }
QPushButton[class="dirbtn"] { font-size:20px; border-radius:12px; }
QPushButton[class="dirbtn"][active="true"] { background-color:#5e6ad2; border:2px solid #828fff; color:#fff; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color:#0f1011; border:1px solid #23252a; border-radius:8px;
    padding:6px 8px; min-height:30px; selection-background-color:#5e6ad2; }
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:#5e6ad2; }
QLineEdit[invalid="true"] { border:2px solid #e5484d; }
QPlainTextEdit { background-color:#050607; border:1px solid #23252a; border-radius:12px;
                 font-family:"Consolas",monospace; font-size:12px; padding:8px; }
QProgressBar { background-color:#0f1011; border:1px solid #23252a; border-radius:8px; height:16px; }
QProgressBar::chunk { background-color:#5e6ad2; border-radius:7px; }
"""
```

ملحوظة عربية: ضع `Tahoma` أو `Segoe UI` بعد Inter في قائمة الخطوط — Inter لا يحتوي حروفاً عربية، وQt سيرجع تلقائياً لخط يدعمها. عناوين لاتينية (PTZ، PING) ستظهر بـ Inter إن توفر، والعربية بخط النظام.

## 3) قواعد التخطيط (Layout)

- **سلم مسافات النظام فقط:** `spacing` = 4 / 8 / 12 / 16 / 24. هوامش البطاقات 16، فجوات بين المجموعات 12–16.
- **البطاقات:** خلفية `surface-1` + حد `hairline` 1px + نصف قطر `rounded.lg` (12px) + حشوة داخلية 16px موحّدة بكل اللوحات.
- **الشريط العلوي:** عنوان بوزن 600 وحجم 19، عناصر التحكم بارتفاع موحّد (34px)، مؤشر الحالة كـ pill صغير بلون دلالي فقط.
- **أزرار الاتجاه/الأزرار الكبيرة:** نصف قطر 12px، والحالة النشطة بلون `primary` وحدّ 2px بلون `primary-hover`.
- **منع التداخل عند ضيق الشاشة:** إذا كان محتوى لوحة أطول من مساحتها، غلّف المحتوى في `QScrollArea` (إطار بلا حدود، تمرير أفقي معطّل) بدل ترك Qt يضغط العناصر فوق بعضها. وارفع الحد الأدنى لارتفاع النافذة فوق مجموع الحدود الدنيا للوحات.
- **ازدحام عناصر ثانوية** (معاينات/أرقام): انقلها لشريط مدمج سفلي داخل نفس البطاقة بدل عمود إضافي.
- **حالات العنصر** لكل زر/حقل: عادي، hover، pressed، disabled (نص `ink-tertiary`)، focus (حد بلون `primary`) — عرّفها كلها في الـ stylesheet دفعة واحدة، ولا تستخدم `setStyleSheet`-inline إلا لمؤشرات الحالة الديناميكية (وفي هذه الحالة أعد استخدام متغيرات النظام).

## 4) قائمة تحقق قبل التسليم

- [ ] كل الألوان من رموز النظام المختار (لا ألوان مخترعة).
- [ ] لون مميز واحد فقط بارزاً؛ الدلالية للحالات فقط.
- [ ] كل المسافات من سلم النظام؛ الأحجام موحّدة (أزرار 34px ارتفاع افتراضي).
- [ ] الخطوط: عناوين 500–600، متن 400، مونو للأرقام/السجلات.
- [ ] صورة الشاشة (offscreen grab) بلا تداخل أو قصّ.
- [ ] وظائف التطبيق الأصلية تعمل كما قبل إعادة التصميم.
