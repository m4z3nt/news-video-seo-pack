from app import factcheck as fc

TRANSCRIPT = (
    "Кабінет міністрів ухвалив проєкт державного бюджету на 2026 рік. "
    "На телемарафон закладено півтора мільярда гривень. "
    "Видатки на оборону становлять 2,8 трильйона гривень. "
    "Про це повідомила прем'єр-міністерка Юлія Свириденко у Києві. "
    "Постраждали дві жінки, ще двадцять п'ять людей евакуювали. "
    "Допомогу отримають 3 000 родин."
)


def test_candidates():
    assert fc.candidates("1,5") == {"1.5"}
    assert fc.candidates("1.50") == {"1.5"}
    assert fc.candidates("3 000") == {"3000"}
    assert fc.candidates("1,500") == {"1.5", "1500"}
    assert fc.candidates("1,500,000") == {"1500000"}
    assert fc.candidates("1,234.56") == {"1234.56"}
    assert fc.candidates("12.05.2025") == {"12", "5", "2025"}


def test_numbers_supported():
    text = "Кабмін ухвалив бюджет-2026: 1,5 млрд грн на телемарафон, 2,8 трлн на оборону, 3000 родин, 2 жінки, 25 людей."
    assert fc.unsupported_numbers(text, [TRANSCRIPT]) == []


def test_numbers_english_format():
    text = "Ukraine's 2026 budget: UAH 1.5 billion for the telethon, UAH 2.8 trillion for defense, 3,000 families."
    assert fc.unsupported_numbers(text, [TRANSCRIPT]) == []


def test_numbers_invented():
    text = "На телемарафон дадуть 1,7 млрд грн, а на оборону 60% бюджету."
    assert fc.unsupported_numbers(text, [TRANSCRIPT]) == ["1,7", "60"]


def test_year_run_is_not_one_number():
    assert [t for t, _ in fc._digit_numbers("у 2026 100 людей")] == ["2026", "100"]


def test_names_supported_with_declension():
    text = "💰 **Кабмін ухвалив бюджет**, — Свириденко\n\nПро це у Києві заявила очільниця уряду."
    assert fc.unsupported_names(text, [TRANSCRIPT]) == []


def test_names_invented():
    text = "Про це заявив міністр фінансів Сергій Марченко під час брифінгу."
    assert fc.unsupported_names(text, [TRANSCRIPT]) == ["Сергій", "Марченко"]


def test_youtube_limits():
    data = {"title": "а" * 120, "description": "", "tags": ["тег"] * 200}
    kinds = [w["type"] for w in fc.check_package("youtube", data, [TRANSCRIPT])]
    assert kinds.count("limit") == 2


def test_telegram_limit_counts_footer_without_markup():
    full = fc.telegram_full_text({"text": "**Заголовок**"})
    assert "**" not in full and "](" not in full and "Сайт" in full
