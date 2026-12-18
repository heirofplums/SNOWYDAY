"""Localized ECHO NANO V3 labels. Only the 200-byte text fields are changed."""
from library_text import LABELS as LIBRARY_LABELS

# Fixed player order. The language picker and record headers stay intact.
LANGUAGES = 'zh-CN zh-TW en ja ko fr de it es pt ru sv th pl da nl el cs tr he ar'.split()

# Both options use the same grammatical form in each language.
SWITCHES = {
    'zh-CN': ('开启', '关闭'),
    'zh-TW': ('開啟', '關閉'),
    'en': ('Enabled', 'Disabled'),
    'ja': ('オン', 'オフ'),
    'ko': ('켜기', '끄기'),
    'fr': ('Activé', 'Désactivé'),
    'de': ('Ein', 'Aus'),
    'it': ('Attivato', 'Disattivato'),
    'es': ('Activado', 'Desactivado'),
    'pt': ('Ativado', 'Desativado'),
    'ru': ('Вкл.', 'Выкл.'),
    'sv': ('På', 'Av'),
    'th': ('เปิด', 'ปิด'),
    'pl': ('Włącz', 'Wyłącz'),
    'da': ('Til', 'Fra'),
    'nl': ('Aan', 'Uit'),
    'el': ('Ενεργό', 'Ανενεργό'),
    'cs': ('Zapnuto', 'Vypnuto'),
    'tr': ('Açık', 'Kapalı'),
    'he': ('פעיל', 'כבוי'),
    'ar': ('تشغيل', 'إيقاف'),
}

# UAC picker title, charging-off notice, then three (mode, feedback) pairs.
# Both the USB DAC shortcut and System Settings use the same resources.
CHARGING = {
    'zh-CN': ('UAC充电模式', '充电已关闭', '手机模式', '电池供电', '电脑模式', '仅USB供电，不充电', '常规模式', 'USB供电并充电'),
    'zh-TW': ('UAC充電模式', '充電已關閉', '手機模式', '電池供電', '電腦模式', '僅USB供電，不充電', '一般模式', 'USB供電並充電'),
    'en': ('UAC charging mode', 'Charging has been turned off', 'Mobile mode', 'Battery power', 'Computer mode', 'Power only, no charging', 'Normal mode', 'USB power and charging'),
    'ja': ('UAC充電モード', '充電オフ', 'スマホモード', 'バッテリー駆動', 'PCモード', 'USB給電のみ', '通常モード', 'USB給電と充電'),
    'ko': ('UAC 충전 모드', '충전 꺼짐', '휴대폰 모드', '배터리 사용', '컴퓨터 모드', 'USB 전원만 사용', '일반 모드', 'USB 전원 및 충전'),
    'fr': ('Mode de charge UAC', 'Charge désactivée', 'Mode mobile', 'Sur batterie', 'Mode ordinateur', 'USB sans charge', 'Mode normal', 'USB avec charge'),
    'de': ('UAC-Lademodus', 'Laden deaktiviert', 'Handymodus', 'Akkubetrieb', 'PC-Modus', 'USB ohne Laden', 'Normalmodus', 'USB mit Laden'),
    'it': ('Modalità di ricarica UAC', 'Ricarica disattivata', 'Modalità telefono', 'A batteria', 'Modalità PC', 'USB senza ricarica', 'Modalità normale', 'USB con ricarica'),
    'es': ('Modo de carga UAC', 'Carga desactivada', 'Modo móvil', 'Con batería', 'Modo PC', 'USB sin carga', 'Modo normal', 'USB con carga'),
    'pt': ('Modo de carga UAC', 'Carga desativada', 'Modo celular', 'Usar bateria', 'Modo PC', 'USB sem carga', 'Modo normal', 'USB com carga'),
    'ru': ('Режим зарядки UAC', 'Зарядка отключена', 'Телефон', 'От аккумулятора', 'Компьютер', 'USB без зарядки', 'Обычный режим', 'USB с зарядкой'),
    'sv': ('UAC-laddningsläge', 'Laddning avstängd', 'Mobilläge', 'Batteridrift', 'Datorläge', 'USB utan laddning', 'Normalläge', 'USB med laddning'),
    'th': ('โหมดชาร์จ UAC', 'ปิดการชาร์จแล้ว', 'โหมดมือถือ', 'ใช้แบตเตอรี่', 'โหมดคอมพิวเตอร์', 'ใช้ไฟ USB โดยไม่ชาร์จ', 'โหมดปกติ', 'ใช้ไฟ USB และชาร์จ'),
    'pl': ('Tryb ładowania UAC', 'Ładowanie wyłączone', 'Tryb telefonu', 'Zasilanie z baterii', 'Tryb PC', 'USB bez ładowania', 'Tryb normalny', 'USB z ładowaniem'),
    'da': ('UAC-opladning', 'Opladning slået fra', 'Mobiltilstand', 'Batteridrift', 'Computertilstand', 'USB uden opladning', 'Normal tilstand', 'USB med opladning'),
    'nl': ('UAC-oplaadmodus', 'Opladen uit', 'Telefoonmodus', 'Op batterij', 'Computermodus', 'USB zonder laden', 'Normale modus', 'USB met laden'),
    'el': ('Λειτουργία φόρτισης UAC', 'Φόρτιση ανενεργή', 'Κινητό', 'Χρήση μπαταρίας', 'Υπολογιστής', 'USB χωρίς φόρτιση', 'Κανονική λειτουργία', 'USB με φόρτιση'),
    'cs': ('Režim nabíjení UAC', 'Nabíjení vypnuto', 'Režim telefonu', 'Napájení z baterie', 'Režim PC', 'USB bez nabíjení', 'Běžný režim', 'USB s nabíjením'),
    'tr': ('UAC şarj modu', 'Şarj kapalı', 'Telefon modu', 'Pille çalışır', 'Bilgisayar modu', 'Yalnızca USB gücü', 'Normal mod', 'USB gücü ve şarj'),
    'he': ('מצב טעינת UAC', 'הטעינה כבויה', 'מצב טלפון', 'שימוש בסוללה', 'מצב מחשב', 'חשמל ללא טעינה', 'מצב רגיל', 'חשמל וטעינה'),
    'ar': ('وضع شحن UAC', 'تم إيقاف الشحن', 'وضع الهاتف', 'طاقة البطارية', 'وضع الكمبيوتر', 'طاقة فقط دون شحن', 'الوضع العادي', 'طاقة وشحن'),
}

# The V3 stock translations often use the term for channel balance twice,
# including on the gain menu. Keep the two controls distinct.
AUDIO = {
    'zh-CN': ('声道平衡', '增益调节', '低增益', '高增益'),
    'zh-TW': ('聲道平衡', '增益調節', '低增益', '高增益'),
    'en': ('Channel Balance', 'Gain Adjustment', 'Low Gain', 'High Gain'),
    'ja': ('左右バランス', 'ゲイン調整', '低ゲイン', '高ゲイン'),
    'ko': ('좌우 밸런스', '게인 조절', '낮은 게인', '높은 게인'),
    'fr': ('Balance gauche/droite', 'Réglage du gain', 'Gain faible', 'Gain élevé'),
    'de': ('Kanalbalance', 'Verstärkung', 'Niedrig', 'Hoch'),
    'it': ('Bilanciamento canali', 'Guadagno', 'Basso', 'Alto'),
    'es': ('Balance de canales', 'Ajuste de ganancia', 'Ganancia baja', 'Ganancia alta'),
    'pt': ('Balanço de canais', 'Ajuste de ganho', 'Ganho baixo', 'Ganho alto'),
    'ru': ('Баланс каналов', 'Усиление', 'Низкое', 'Высокое'),
    'sv': ('Kanalbalans', 'Förstärkning', 'Låg', 'Hög'),
    'th': ('สมดุลซ้ายขวา', 'ปรับเกน', 'เกนต่ำ', 'เกนสูง'),
    'pl': ('Balans kanałów', 'Wzmocnienie', 'Niskie', 'Wysokie'),
    'da': ('Kanalbalance', 'Forstærkning', 'Lav', 'Høj'),
    'nl': ('Kanaalbalans', 'Versterking', 'Laag', 'Hoog'),
    'el': ('Ισορροπία καναλιών', 'Ενίσχυση', 'Χαμηλή', 'Υψηλή'),
    'cs': ('Vyvážení kanálů', 'Zesílení', 'Nízké', 'Vysoké'),
    'tr': ('Kanal dengesi', 'Kazanç ayarı', 'Düşük kazanç', 'Yüksek kazanç'),
    'he': ('איזון ערוצים', 'הגברה', 'הגברה נמוכה', 'הגברה גבוהה'),
    'ar': ('توازن القنوات', 'ضبط الكسب', 'كسب منخفض', 'كسب مرتفع'),
}

# Shared Music Playback / Media Library rows.
BROWSER = {
    'zh-CN': ('媒体库', '正在播放', '所有音乐', '专辑', '流派', '文件夹', '更新媒体库'),
    'zh-TW': ('媒體庫', '正在播放', '所有音樂', '專輯', '曲風', '資料夾', '更新媒體庫'),
    'en': ('Media Library', 'Now Playing', 'All Songs', 'Albums', 'Genres', 'Folder Navigation', 'Media Library Refresh'),
    'ja': ('メディアライブラリ', '再生中', 'すべての曲', 'アルバム', 'ジャンル', 'フォルダ一覧', 'ライブラリ更新'),
    'ko': ('미디어 라이브러리', '지금 재생 중', '모든 곡', '앨범', '장르', '폴더 탐색', '라이브러리 새로고침'),
    'fr': ('Médiathèque', 'Lecture en cours', 'Tous les titres', 'Albums', 'Genres', 'Dossiers', 'Actualiser la médiathèque'),
    'de': ('Musikbibliothek', 'Aktueller Titel', 'Alle Titel', 'Alben', 'Musikgenres', 'Ordner', 'Bibliothek aktualisieren'),
    'it': ('Libreria musicale', 'In riproduzione', 'Tutti i brani', 'Album', 'Generi', 'Cartelle', 'Aggiorna libreria'),
    'es': ('Biblioteca', 'En reproducción', 'Todas las canciones', 'Álbumes', 'Géneros', 'Carpetas', 'Actualizar biblioteca'),
    'pt': ('Biblioteca', 'Em reprodução', 'Todas as músicas', 'Álbuns', 'Gêneros', 'Pastas', 'Atualizar biblioteca'),
    'ru': ('Медиатека', 'Сейчас играет', 'Все песни', 'Альбомы', 'Жанры', 'Папки', 'Обновить медиатеку'),
    'sv': ('Musikbibliotek', 'Nu spelas', 'Alla låtar', 'Album', 'Genrer', 'Mappar', 'Uppdatera bibliotek'),
    'th': ('คลังเพลง', 'กำลังเล่น', 'เพลงทั้งหมด', 'อัลบั้ม', 'แนวเพลง', 'โฟลเดอร์', 'อัปเดตคลังเพลง'),
    'pl': ('Biblioteka', 'Teraz odtwarzane', 'Wszystkie utwory', 'Albumy', 'Gatunki', 'Foldery', 'Odśwież bibliotekę'),
    'da': ('Musikbibliotek', 'Afspilles nu', 'Alle sange', 'Album', 'Genrer', 'Mapper', 'Opdater bibliotek'),
    'nl': ('Muziekbibliotheek', 'Nu afgespeeld', 'Alle nummers', 'Albums', 'Genres', 'Mappen', 'Bibliotheek bijwerken'),
    'el': ('Μουσική βιβλιοθήκη', 'Τώρα παίζει', 'Όλα τα τραγούδια', 'Άλμπουμ', 'Είδη μουσικής', 'Φάκελοι', 'Ανανέωση βιβλιοθήκης'),
    'cs': ('Hudební knihovna', 'Právě hraje', 'Všechny skladby', 'Alba', 'Žánry', 'Složky', 'Obnovit knihovnu'),
    'tr': ('Müzik kitaplığı', 'Şimdi çalıyor', 'Tüm şarkılar', 'Albümler', 'Türler', 'Klasörler', 'Kitaplığı yenile'),
    'he': ('ספריית מוזיקה', 'מתנגן כעת', 'כל השירים', 'אלבומים', 'סגנונות', 'תיקיות', 'רענון הספרייה'),
    'ar': ('مكتبة الموسيقى', 'قيد التشغيل', 'كل الأغاني', 'الألبومات', 'الأنواع الموسيقية', 'المجلدات', 'تحديث المكتبة'),
}


def shared_labels(lang):
    locale = LANGUAGES[lang]
    on, off = SWITCHES[locale]
    labels = dict.fromkeys((0xf8, 0xfb, 0x126, 0x138, 0x13f), off)
    labels.update(dict.fromkeys((0xf9, 0x127), on))
    for ids, translations in (
        ((0x75, 0x74, 0x79, 0x76, 0x7a, 0x77, 0x7b, 0x78), CHARGING),
        ((0x109, 0x10b, 0x10c, 0x10d), AUDIO),
        ((0x58, 0x59, 0x5a, 0x5c, 0x5d, 0x5f, 0x62), BROWSER),
    ):
        labels.update(zip(ids, translations[locale], strict=True))
    # Keep the existing English distinction between Shuffle and Shuffle Play.
    if locale != 'en':
        labels[0xf6] = LIBRARY_LABELS[0x85][lang]
    return labels


def apply(image, changes):
    for lang in range(len(LANGUAGES)):
        for sid, text in shared_labels(lang).items():
            data = text.encode('utf-16-le')
            if not text.strip() or '\0' in text or len(data) > 198:
                raise ValueError(f'Invalid {LANGUAGES[lang]} text at {sid:#x}')
            off = image.lang_text(lang, sid)
            if image.d[off:off+200] == data.ljust(200, b'\0'):
                continue
            image.patch_lang(lang, sid, data + b'\0\0')
            changes.append(dict(kind='localized_label', offset=off, length=200))
