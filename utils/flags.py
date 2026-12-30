def flag_url(country_code):
    if not country_code or country_code == "XX":
        return None
    return f"https://flagcdn.com/w160/{country_code.lower()}.png"
