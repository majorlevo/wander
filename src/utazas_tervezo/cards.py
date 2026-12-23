"""10 nyelvű offline cöliákia éttermi kártyák.

Fontos szerződés (glutenmentes-radar/CONTRACTS.md):
- Tiltott szavak sehol nem szerepelnek.
- A magyar (HU) kivételével minden kártya `verified=False` ("ellenőrizetlen fordítás").
"""

from __future__ import annotations

from .models import CeliacCard

LANGUAGE_CODES: tuple[str, ...] = ("HU", "EN", "DE", "IT", "FR", "ES", "PL", "HR", "CZ", "JA")

CELIAC_CARDS: tuple[CeliacCard, ...] = (
    CeliacCard(
        code="HU",
        language_name_hu="Magyar",
        language_name_native="Magyar",
        headline="Cöliákiám van — szigorúan gluténmentes étrendre van szükségem",
        greeting="Jó napot kívánok! Köszönöm a segítségét.",
        body=(
            "Orvosi okból (cöliákia) a legkisebb mennyiségű glutén is megbetegít. "
            "Kérem, csak olyan ételt készítsenek nekem, amely teljesen mentes ezektől az összetevőktől:"
        ),
        avoid_label="Nem fogyaszthatok:",
        avoid_items=(
            "Búza (tönköly, durum, kamut, búzadara, kuszkusz, bulgur)",
            "Rozs",
            "Árpa és árpamaláta",
            "Zab (kivéve a külön gluténmentesként jelölt zabot)",
            "Zsemlemorzsa, panír, lisztes rántás és habarás",
            "Hagyományos szójaszósz (búzát tartalmazhat)",
            "Sör (kivéve a gluténmentesként jelölt sört)",
            "Leveskocka, kész szósz, pác, fűszerkeverék (kérem, nézzék meg a címkét)",
        ),
        contamination_label="Keresztszennyeződés elkerülése:",
        contamination_text=(
            "Kérem, használjanak tiszta vágódeszkát, kést, edényt és frissen mosott kezet. "
            "Ne készítsék az ételemet ugyanabban az olajban (fritőzben), főzővízben, "
            "kenyérpirítóban vagy letöröletlen grilllapon, ahol búzás/panírozott étel készült."
        ),
        question="Tudna ajánlani olyan ételt, amelyet ezek betartásával el tudnak készíteni?",
        thanks="Nagyon köszönöm a figyelmét és a megértését!",
        verified=True,
    ),
    CeliacCard(
        code="EN",
        language_name_hu="Angol",
        language_name_native="English",
        headline="I have celiac disease — I require a strictly gluten-free meal",
        greeting="Hello! Thank you very much for your help.",
        body=(
            "For medical reasons (celiac disease), even a tiny trace of gluten makes me very ill. "
            "Please prepare my food without any of the following ingredients:"
        ),
        avoid_label="I cannot eat:",
        avoid_items=(
            "Wheat (including spelt, durum, kamut, semolina, couscous, bulgur)",
            "Rye",
            "Barley and barley malt",
            "Oats (unless specifically labeled gluten-free)",
            "Breadcrumbs, batter, and sauces thickened with flour",
            "Regular soy sauce (often contains wheat)",
            "Beer (unless labeled gluten-free)",
            "Stock cubes, ready-made sauces, marinades, spice mixes (please check the label)",
        ),
        contamination_label="Avoiding cross-contact:",
        contamination_text=(
            "Please use a clean cutting board, knife, utensils, and freshly washed hands. "
            "Please do not cook my food in the same fryer oil, boiling water, toaster, "
            "or uncleaned grill used for bread, pasta, or breaded items."
        ),
        question="Could you please tell me which dishes can be prepared this way?",
        thanks="Thank you very much for your care and understanding!",
        verified=False,
    ),
    CeliacCard(
        code="DE",
        language_name_hu="Német",
        language_name_native="Deutsch",
        headline="Ich habe Zöliakie — ich muss mich streng glutenfrei ernähren",
        greeting="Guten Tag! Vielen Dank für Ihre Hilfe.",
        body=(
            "Aus medizinischen Gründen (Zöliakie) werde ich selbst von kleinsten Spuren Gluten krank. "
            "Bitte bereiten Sie mein Essen vollständig ohne folgende Zutaten zu:"
        ),
        avoid_label="Ich darf nicht essen:",
        avoid_items=(
            "Weizen (auch Dinkel, Hartweizen, Kamut, Grieß, Couscous, Bulgur)",
            "Roggen",
            "Gerste und Gerstenmalz",
            "Hafer (außer ausdrücklich als glutenfrei gekennzeichnet)",
            "Semmelbrösel, Panade sowie mit Mehl gebundene Soßen",
            "Herkömmliche Sojasoße (enthält oft Weizen)",
            "Bier (außer als glutenfrei gekennzeichnetes)",
            "Brühwürfel, Fertigsoßen, Marinaden, Gewürzmischungen (bitte das Etikett prüfen)",
        ),
        contamination_label="Kreuzkontamination vermeiden:",
        contamination_text=(
            "Bitte verwenden Sie ein sauberes Schneidebrett, Messer, saubere Pfannen/Töpfe und frisch gewaschene Hände. "
            "Bitte garen Sie mein Essen nicht im selben Frittieröl, Kochwasser, Toaster "
            "oder auf derselben ungereinigten Grillfläche wie Brot, Pasta oder panierte Speisen."
        ),
        question="Welche Gerichte können Sie auf diese Weise zubereiten?",
        thanks="Herzlichen Dank für Ihre Mühe und Ihr Verständnis!",
        verified=False,
    ),
    CeliacCard(
        code="IT",
        language_name_hu="Olasz",
        language_name_native="Italiano",
        headline="Sono celiaco/a — devo seguire una dieta rigorosamente senza glutine",
        greeting="Buongiorno! Grazie mille per il suo aiuto.",
        body=(
            "Per motivi medici (celiachia), anche una minima traccia di glutine mi fa stare molto male. "
            "Per favore, preparate il mio piatto senza alcuno di questi ingredienti:"
        ),
        avoid_label="Non posso mangiare:",
        avoid_items=(
            "Grano/frumento (inclusi farro, grano duro, kamut, semola, couscous, bulgur)",
            "Segale",
            "Orzo e malto d'orzo",
            "Avena (salvo se espressamente indicata senza glutine)",
            "Pangrattato, panatura e salse addensate con farina",
            "Salsa di soia tradizionale (spesso contiene grano)",
            "Birra (salvo se indicata senza glutine)",
            "Dadi da brodo, salse pronte, marinate, miscele di spezie (controllate l'etichetta, per favore)",
        ),
        contamination_label="Evitare la contaminazione crociata:",
        contamination_text=(
            "Per favore, usate tagliere, coltello, pentole e utensili puliti, e mani appena lavate. "
            "Non cuocete il mio cibo nello stesso olio della friggitrice, nella stessa acqua di cottura, "
            "nello stesso tostapane o sulla stessa piastra non pulita usata per pane, pasta o cibi impanati."
        ),
        question="Può indicarmi quali piatti possono essere preparati in questo modo?",
        thanks="Grazie di cuore per l'attenzione e la comprensione!",
        verified=False,
    ),
    CeliacCard(
        code="FR",
        language_name_hu="Francia",
        language_name_native="Français",
        headline="J'ai la maladie cœliaque — je dois manger strictement sans gluten",
        greeting="Bonjour ! Merci beaucoup pour votre aide.",
        body=(
            "Pour des raisons médicales (maladie cœliaque), même une infime trace de gluten me rend malade. "
            "Veuillez préparer mon repas sans aucun des ingrédients suivants :"
        ),
        avoid_label="Je ne peux pas manger :",
        avoid_items=(
            "Blé (y compris épeautre, blé dur, kamut, semoule, couscous, boulgour)",
            "Seigle",
            "Orge et malt d'orge",
            "Avoine (sauf mention spécifique sans gluten)",
            "Chapelure, panure et sauces liées à la farine",
            "Sauce soja classique (contient souvent du blé)",
            "Bière (sauf mention sans gluten)",
            "Bouillons en cube, sauces toutes prêtes, marinades, mélanges d'épices (merci de vérifier l'étiquette)",
        ),
        contamination_label="Éviter la contamination croisée :",
        contamination_text=(
            "Merci d'utiliser une planche à découper, un couteau et des ustensiles propres, avec des mains fraîchement lavées. "
            "Ne cuisez pas mon plat dans la même huile de friteuse, la même eau de cuisson, "
            "le même grille-pain ou sur un gril non nettoyé utilisé pour du pain, des pâtes ou des aliments panés."
        ),
        question="Quels plats pourriez-vous préparer en respectant ces précautions ?",
        thanks="Merci infiniment pour votre attention et votre compréhension !",
        verified=False,
    ),
    CeliacCard(
        code="ES",
        language_name_hu="Spanyol",
        language_name_native="Español",
        headline="Tengo enfermedad celíaca — necesito una comida estrictamente sin gluten",
        greeting="¡Hola! Muchas gracias por su ayuda.",
        body=(
            "Por motivos médicos (celiaquía), incluso una mínima traza de gluten me enferma gravemente. "
            "Por favor, preparen mi comida sin ninguno de los siguientes ingredientes:"
        ),
        avoid_label="No puedo comer:",
        avoid_items=(
            "Trigo (incluidos espelta, trigo duro, kamut, sémola, cuscús, bulgur)",
            "Centeno",
            "Cebada y malta de cebada",
            "Avena (salvo si está etiquetada específicamente sin gluten)",
            "Pan rallado, rebozados y salsas espesadas con harina",
            "Salsa de soja común (suele contener trigo)",
            "Cerveza (salvo si está etiquetada sin gluten)",
            "Cubitos de caldo, salsas preparadas, adobos, mezclas de especias (por favor, revisen la etiqueta)",
        ),
        contamination_label="Evitar la contaminación cruzada:",
        contamination_text=(
            "Por favor, utilicen tabla de cortar, cuchillo y utensilios limpios, y manos recién lavadas. "
            "No cocinen mi comida en el mismo aceite de freidora, la misma agua de cocción, "
            "la misma tostadora ni en una plancha sin limpiar usada para pan, pasta o rebozados."
        ),
        question="¿Podría indicarme qué platos pueden preparar de esta manera?",
        thanks="¡Muchas gracias por su cuidado y comprensión!",
        verified=False,
    ),
    CeliacCard(
        code="PL",
        language_name_hu="Lengyel",
        language_name_native="Polski",
        headline="Mam celiakię — muszę stosować ścisłą dietę bezglutenową",
        greeting="Dzień dobry! Bardzo dziękuję za pomoc.",
        body=(
            "Ze względów medycznych (celiakia) nawet najmniejsza ilość glutenu powoduje u mnie chorobę. "
            "Proszę o przygotowanie posiłku całkowicie bez następujących składników:"
        ),
        avoid_label="Nie mogę jeść:",
        avoid_items=(
            "Pszenica (w tym orkisz, durum, kamut, kasza manna, kuskus, bulgur)",
            "Żyto",
            "Jęczmień i słód jęczmienny",
            "Owies (chyba że wyraźnie oznaczony jako bezglutenowy)",
            "Bułka tarta, panierka i sosy zagęszczane mąką",
            "Zwykły sos sojowy (często zawiera pszenicę)",
            "Piwo (chyba że oznaczone jako bezglutenowe)",
            "Kostki rosołowe, gotowe sosy, marynaty, mieszanki przypraw (proszę sprawdzić etykietę)",
        ),
        contamination_label="Unikanie zanieczyszczenia krzyżowego:",
        contamination_text=(
            "Proszę użyć czystej deski do krojenia, noża, naczyń oraz świeżo umytych rąk. "
            "Proszę nie przygotowywać mojego jedzenia w tym samym oleju we frytkownicy, tej samej wodzie, "
            "tym samym tosterze ani na nieumytym grillu po pieczywie, makaronie lub daniach panierowanych."
        ),
        question="Czy może Pan/Pani polecić dania, które można przygotować w ten sposób?",
        thanks="Bardzo dziękuję za uwagę i wyrozumiałość!",
        verified=False,
    ),
    CeliacCard(
        code="HR",
        language_name_hu="Horvát",
        language_name_native="Hrvatski",
        headline="Imam celijakiju — potrebna mi je strogo bezglutenska prehrana",
        greeting="Dobar dan! Puno vam hvala na pomoći.",
        body=(
            "Iz medicinskih razloga (celijakija), čak i najmanja količina glutena uzrokuje mi tegobe. "
            "Molim vas da moje jelo pripremite bez ikojeg od sljedećih sastojaka:"
        ),
        avoid_label="Ne smijem jesti:",
        avoid_items=(
            "Pšenica (uključujući pir, durum, kamut, griz, kus-kus, bulgur)",
            "Raž",
            "Ječam i ječmeni slad",
            "Zob (osim ako je posebno označena bez glutena)",
            "Krušne mrvice, paniranje i umaci zgusnuti brašnom",
            "Obični soja umak (često sadrži pšenicu)",
            "Pivo (osim ako je označeno bez glutena)",
            "Kocke za juhu, gotovi umaci, marinade, mješavine začina (molim vas, provjerite deklaraciju)",
        ),
        contamination_label="Izbjegavanje križne kontaminacije:",
        contamination_text=(
            "Molim vas, koristite čistu dasku za rezanje, nož, posuđe i svježe oprane ruke. "
            "Molim vas da moje jelo ne pripremate u istom ulju u fritezi, istoj vodi za kuhanje, "
            "istom tosteru niti na neočišćenom roštilju gdje su se pekli kruh, tjestenina ili pohana jela."
        ),
        question="Koja jela možete pripremiti uz pridržavanje ovih pravila?",
        thanks="Puno hvala na vašoj pažnji i razumijevanju!",
        verified=False,
    ),
    CeliacCard(
        code="CZ",
        language_name_hu="Cseh",
        language_name_native="Čeština",
        headline="Mám celiakii — potřebuji přísně bezlepkové jídlo",
        greeting="Dobrý den! Moc děkuji za vaši pomoc.",
        body=(
            "Ze zdravotních důvodů (celiakie) mi i nepatrné množství lepku způsobuje potíže. "
            "Prosím, připravte mi jídlo zcela bez následujících surovin:"
        ),
        avoid_label="Nesmím jíst:",
        avoid_items=(
            "Pšenice (včetně špaldy, tvrdé pšenice, kamutu, krupice, kuskusu, bulguru)",
            "Žito",
            "Ječmen a ječný slad",
            "Oves (pokud není výslovně označen jako bezlepkový)",
            "Strouhanka, trojobal a omáčky zahuštěné moukou",
            "Běžná sójová omáčka (často obsahuje pšenici)",
            "Pivo (pokud není označeno jako bezlepkové)",
            "Bujónové kostky, hotové omáčky, marinády, směsi koření (zkontrolujte prosím etiketu)",
        ),
        contamination_label="Zamezení křížové kontaminaci:",
        contamination_text=(
            "Použijte prosím čisté prkénko, nůž, nádobí a čerstvě umyté ruce. "
            "Nepřipravujte prosím mé jídlo ve stejném oleji ve fritéze, ve stejné vodě na vaření, "
            "ve stejném toustovači ani na neočištěném grilu po pečivu, těstovinách nebo smažených jídlech."
        ),
        question="Která jídla prosím dokážete připravit tímto způsobem?",
        thanks="Mnohokrát děkuji za vaši péči a pochopení!",
        verified=False,
    ),
    CeliacCard(
        code="JA",
        language_name_hu="Japán",
        language_name_native="日本語",
        headline="セリアック病のため、厳格なグルテンフリーの食事が必要です",
        greeting="こんにちは。ご協力ありがとうございます。",
        body=(
            "医療上の理由（セリアック病）により、ごく微量のグルテンでも体調を崩してしまいます。"
            "以下の原材料を一切使わずに調理していただけますでしょうか。"
        ),
        avoid_label="食べられないもの：",
        avoid_items=(
            "小麦（スペルト小麦、デュラム、セモリナ、クスクス、ブルグルを含む）",
            "ライ麦",
            "大麦・大麦麦芽",
            "オーツ麦（グルテンフリー表示のあるものを除く）",
            "パン粉、揚げ物の衣、小麦粉でとろみをつけたソースやルー",
            "通常の醤油（小麦を含む場合があります）",
            "ビール（グルテンフリー表示のあるものを除く）",
            "固形ブイヨン・だしの素、市販のソースやたれ、漬けだれ、ミックススパイス（原材料表示をご確認ください）",
            "うどん、ラーメン、小麦を含むそば、麦味噌",
        ),
        contamination_label="コンタミネーション（交差接触）の防止：",
        contamination_text=(
            "清潔なまな板、包丁、調理器具を使い、手も洗っていただけると助かります。"
            "パンや麺類、揚げ物と同じフライヤーの油、同じ茹で汁、同じトースター、"
            "掃除していない鉄板・グリルでの調理は避けてください。"
        ),
        question="これらの条件で調理できるお料理はどれでしょうか？",
        thanks="ご配慮とご理解に心より感謝いたします。",
        verified=False,
    ),
)

_CARDS_BY_CODE: dict[str, CeliacCard] = {card.code: card for card in CELIAC_CARDS}


def list_cards(codes: list[str] | tuple[str, ...] | None = None) -> list[CeliacCard]:
    """Kártyák lekérése; ha `codes` megadva, abban a sorrendben szűrve."""
    if not codes:
        return list(CELIAC_CARDS)
    result: list[CeliacCard] = []
    seen: set[str] = set()
    for raw in codes:
        code = raw.strip().upper()
        if code not in _CARDS_BY_CODE:
            raise ValueError(f"Ismeretlen nyelvkód: {raw!r}. Elérhető: {', '.join(LANGUAGE_CODES)}")
        if code not in seen:
            seen.add(code)
            result.append(_CARDS_BY_CODE[code])
    return result


def get_card(code: str) -> CeliacCard:
    norm = code.strip().upper()
    if norm not in _CARDS_BY_CODE:
        raise ValueError(f"Ismeretlen nyelvkód: {code!r}")
    return _CARDS_BY_CODE[norm]
