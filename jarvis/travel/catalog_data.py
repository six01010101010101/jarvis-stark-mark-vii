"""Catálogo offline de estados, capitais, cidades do Brasil e destinos internacionais."""

from __future__ import annotations

from jarvis.travel.models import LocationPoint

# (chaves_normalizadas, LocationPoint)
CATALOG_ENTRIES: tuple[tuple[tuple[str, ...], LocationPoint], ...] = (
    # --- Sudeste ---
    (("sao paulo", "sp", "sampa", "gru", "cgh", "guarulhos"), LocationPoint("São Paulo", "SP", "Brasil", "BR", "GRU", -23.5505, -46.6333, True, "sao-paulo-sp", "SE")),
    (("campinas", "vcp", "viracopos"), LocationPoint("Campinas", "SP", "Brasil", "BR", "VCP", -22.9099, -47.0626, True, "campinas-sp", "SE")),
    (("ribeirao preto", "rao"), LocationPoint("Ribeirão Preto", "SP", "Brasil", "BR", "RAO", -21.1704, -47.8103, True, "ribeirao-preto-sp", "SE")),
    (("santos", "baixada santista"), LocationPoint("Santos", "SP", "Brasil", "BR", "CGH", -23.9608, -46.3336, True, "santos-sp", "SE")),
    (("campos do jordao",), LocationPoint("Campos do Jordão", "SP", "Brasil", "BR", "GRU", -22.7396, -45.5913, True, "campos-do-jordao-sp", "SE")),
    (("rio de janeiro", "rio", "rj", "gig", "sdu", "galeao", "santos dumont"), LocationPoint("Rio de Janeiro", "RJ", "Brasil", "BR", "GIG", -22.9068, -43.1729, True, "rio-de-janeiro-rj", "SE")),
    (("buzios", "armacao dos buzios"), LocationPoint("Búzios", "RJ", "Brasil", "BR", "GIG", -22.7469, -41.8817, True, "armacao-dos-buzios-rj", "SE")),
    (("belo horizonte", "bh", "minas gerais", "minas", "mg", "cnf", "confins"), LocationPoint("Belo Horizonte", "MG", "Brasil", "BR", "CNF", -19.9167, -43.9345, True, "belo-horizonte-mg", "SE")),
    (("uberlandia", "udi"), LocationPoint("Uberlândia", "MG", "Brasil", "BR", "UDI", -18.9186, -48.2772, True, "uberlandia-mg", "SE")),
    (("vitoria", "espirito santo", "es", "vix"), LocationPoint("Vitória", "ES", "Brasil", "BR", "VIX", -20.3155, -40.3128, True, "vitoria-es", "SE")),
    # --- Sul ---
    (("curitiba", "parana", "pr", "cwb"), LocationPoint("Curitiba", "PR", "Brasil", "BR", "CWB", -25.4284, -49.2733, True, "curitiba-pr", "S")),
    (("foz do iguacu", "foz", "iguacu", "igu"), LocationPoint("Foz do Iguaçu", "PR", "Brasil", "BR", "IGU", -25.5163, -54.5854, True, "foz-do-iguacu-pr", "S")),
    (("londrina", "ldb"), LocationPoint("Londrina", "PR", "Brasil", "BR", "LDB", -23.3045, -51.1696, True, "londrina-pr", "S")),
    (("maringa", "mgf"), LocationPoint("Maringá", "PR", "Brasil", "BR", "MGF", -23.4205, -51.9333, True, "maringa-pr", "S")),
    (("florianopolis", "floripa", "santa catarina", "sc", "fln"), LocationPoint("Florianópolis", "SC", "Brasil", "BR", "FLN", -27.5954, -48.5480, True, "florianopolis-sc", "S")),
    (("balneario camboriu", "camboriu", "navegantes", "nvt"), LocationPoint("Balneário Camboriú", "SC", "Brasil", "BR", "NVT", -26.9906, -48.6348, True, "balneario-camboriu-sc", "S")),
    (("joinville", "joi"), LocationPoint("Joinville", "SC", "Brasil", "BR", "JOI", -26.3045, -48.8487, True, "joinville-sc", "S")),
    (("porto alegre", "rio grande do sul", "rs", "poa"), LocationPoint("Porto Alegre", "RS", "Brasil", "BR", "POA", -30.0346, -51.2177, True, "porto-alegre-rs", "S")),
    (("gramado", "canela", "serra gaucha"), LocationPoint("Gramado", "RS", "Brasil", "BR", "POA", -29.3746, -50.8764, True, "gramado-rs", "S")),
    # --- Centro-Oeste ---
    (("brasilia", "distrito federal", "df", "bsb"), LocationPoint("Brasília", "DF", "Brasil", "BR", "BSB", -15.7975, -47.8919, True, "brasilia-df", "CO")),
    (("goiania", "goias", "go", "gyn"), LocationPoint("Goiânia", "GO", "Brasil", "BR", "GYN", -16.6869, -49.2648, True, "goiania-go", "CO")),
    (("cuiaba", "mato grosso", "mt", "cgb"), LocationPoint("Cuiabá", "MT", "Brasil", "BR", "CGB", -15.6014, -56.0979, True, "cuiaba-mt", "CO")),
    (("campo grande", "mato grosso do sul", "ms", "cgr"), LocationPoint("Campo Grande", "MS", "Brasil", "BR", "CGR", -20.4697, -54.6201, True, "campo-grande-ms", "CO")),
    (("bonito", "byo"), LocationPoint("Bonito", "MS", "Brasil", "BR", "CGR", -21.1261, -56.4836, True, "bonito-ms", "CO")),
    # --- Nordeste ---
    (("salvador", "bahia", "ba", "ssa"), LocationPoint("Salvador", "BA", "Brasil", "BR", "SSA", -12.9714, -38.5014, True, "salvador-ba", "NE")),
    (("porto seguro", "bps"), LocationPoint("Porto Seguro", "BA", "Brasil", "BR", "BPS", -16.4435, -39.0643, True, "porto-seguro-ba", "NE")),
    (("recife", "pernambuco", "pe", "rec", "nordeste"), LocationPoint("Recife", "PE", "Brasil", "BR", "REC", -8.0476, -34.8770, True, "recife-pe", "NE")),
    (("fernando de noronha", "noronha", "fen"), LocationPoint("Fernando de Noronha", "PE", "Brasil", "BR", "FEN", -3.8549, -32.4233, False, "", "NE")),
    (("fortaleza", "ceara", "ce", "for"), LocationPoint("Fortaleza", "CE", "Brasil", "BR", "FOR", -3.7319, -38.5267, True, "fortaleza-ce", "NE")),
    (("jericoacoara", "jeri", "jjd"), LocationPoint("Jericoacoara", "CE", "Brasil", "BR", "JJD", -2.7975, -40.5122, True, "jijoca-de-jericoacoara-ce", "NE")),
    (("natal", "rio grande do norte", "rn", "nat"), LocationPoint("Natal", "RN", "Brasil", "BR", "NAT", -5.7945, -35.2110, True, "natal-rn", "NE")),
    (("joao pessoa", "paraiba", "pb", "jpa"), LocationPoint("João Pessoa", "PB", "Brasil", "BR", "JPA", -7.1195, -34.8450, True, "joao-pessoa-pb", "NE")),
    (("maceio", "alagoas", "al", "mcz"), LocationPoint("Maceió", "AL", "Brasil", "BR", "MCZ", -9.6498, -35.7089, True, "maceio-al", "NE")),
    (("aracaju", "sergipe", "se", "aju"), LocationPoint("Aracaju", "SE", "Brasil", "BR", "AJU", -10.9472, -37.0731, True, "aracaju-se", "NE")),
    (("sao luis", "maranhao", "ma", "slz"), LocationPoint("São Luís", "MA", "Brasil", "BR", "SLZ", -2.5307, -44.3068, True, "sao-luis-ma", "NE")),
    (("teresina", "piaui", "pi", "the"), LocationPoint("Teresina", "PI", "Brasil", "BR", "THE", -5.0920, -42.8038, True, "teresina-pi", "NE")),
    # --- Norte ---
    (("manaus", "amazonas", "am", "mao"), LocationPoint("Manaus", "AM", "Brasil", "BR", "MAO", -3.1190, -60.0217, False, "", "N")),
    (("belem", "para", "pa", "bel"), LocationPoint("Belém", "PA", "Brasil", "BR", "BEL", -1.4558, -48.4902, True, "belem-pa", "N")),
    (("palmas", "tocantins", "to", "pmw"), LocationPoint("Palmas", "TO", "Brasil", "BR", "PMW", -10.1840, -48.3336, True, "palmas-to", "N")),
    (("porto velho", "rondonia", "ro", "pvh"), LocationPoint("Porto Velho", "RO", "Brasil", "BR", "PVH", -8.7612, -63.9004, True, "porto-velho-ro", "N")),
    (("rio branco", "acre", "ac", "rbr"), LocationPoint("Rio Branco", "AC", "Brasil", "BR", "RBR", -9.9754, -67.8249, True, "rio-branco-ac", "N")),
    (("macapa", "amapa", "ap", "mcp"), LocationPoint("Macapá", "AP", "Brasil", "BR", "MCP", 0.0349, -51.0694, False, "", "N")),
    (("boa vista", "roraima", "rr", "bvb"), LocationPoint("Boa Vista", "RR", "Brasil", "BR", "BVB", 2.8235, -60.6758, False, "", "N")),
    # --- América do Sul ---
    (("buenos aires", "argentina", "eze", "aep"), LocationPoint("Buenos Aires", "", "Argentina", "AR", "EZE", -34.6037, -58.3816, True, "buenos-aires-ar", "SA")),
    (("bariloche", "brc"), LocationPoint("Bariloche", "", "Argentina", "AR", "BRC", -41.1335, -71.3103, True, "", "SA")),
    (("mendoza", "mdz"), LocationPoint("Mendoza", "", "Argentina", "AR", "MDZ", -32.8895, -68.8458, True, "", "SA")),
    (("santiago", "chile", "scl"), LocationPoint("Santiago", "", "Chile", "CL", "SCL", -33.4489, -70.6693, True, "santiago-cl", "SA")),
    (("montevideu", "montevideo", "uruguai", "mvd"), LocationPoint("Montevidéu", "", "Uruguai", "UY", "MVD", -34.9011, -56.1645, True, "montevideu-uy", "SA")),
    (("punta del este", "pdp"), LocationPoint("Punta del Este", "", "Uruguai", "UY", "PDP", -34.9667, -54.9500, True, "", "SA")),
    (("assuncao", "asuncion", "paraguai", "asu"), LocationPoint("Assunção", "", "Paraguai", "PY", "ASU", -25.2637, -57.5759, True, "assuncao-py", "SA")),
    (("bogota", "colombia", "bog"), LocationPoint("Bogotá", "", "Colômbia", "CO", "BOG", 4.7110, -74.0721, False, "", "SA")),
    (("cartagena", "ctg"), LocationPoint("Cartagena", "", "Colômbia", "CO", "CTG", 10.3910, -75.4794, False, "", "SA")),
    (("lima", "peru", "lim"), LocationPoint("Lima", "", "Peru", "PE", "LIM", -12.0464, -77.0428, False, "", "SA")),
    (("cusco", "cuzco", "cuz"), LocationPoint("Cusco", "", "Peru", "PE", "CUZ", -13.5319, -71.9675, False, "", "SA")),
    # --- América do Norte & Caribe ---
    (("miami", "florida", "mia", "estados unidos", "eua", "usa"), LocationPoint("Miami", "FL", "Estados Unidos", "US", "MIA", 25.7617, -80.1918, False, "", "NA")),
    (("orlando", "mco", "disney"), LocationPoint("Orlando", "FL", "Estados Unidos", "US", "MCO", 28.5383, -81.3792, False, "", "NA")),
    (("nova york", "nova iorque", "new york", "ny", "nyc", "jfk"), LocationPoint("Nova York", "NY", "Estados Unidos", "US", "JFK", 40.7128, -74.0060, False, "", "NA")),
    (("los angeles", "california", "lax"), LocationPoint("Los Angeles", "CA", "Estados Unidos", "US", "LAX", 34.0522, -118.2437, False, "", "NA")),
    (("las vegas", "las"), LocationPoint("Las Vegas", "NV", "Estados Unidos", "US", "LAS", 36.1699, -115.1398, False, "", "NA")),
    (("cancun", "mexico", "cun"), LocationPoint("Cancún", "", "México", "MX", "CUN", 21.1619, -86.8515, False, "", "NA")),
    (("cidade do mexico", "mex"), LocationPoint("Cidade do México", "", "México", "MX", "MEX", 19.4326, -99.1332, False, "", "NA")),
    (("toronto", "canada", "yyz"), LocationPoint("Toronto", "", "Canadá", "CA", "YYZ", 43.6532, -79.3832, False, "", "NA")),
    (("panama", "cidade do panama", "pty"), LocationPoint("Cidade do Panamá", "", "Panamá", "PA", "PTY", 8.9824, -79.5199, False, "", "NA")),
    # --- Europa ---
    (("lisboa", "portugal", "europa", "lis"), LocationPoint("Lisboa", "", "Portugal", "PT", "LIS", 38.7223, -9.1393, False, "", "EU")),
    (("porto", "opo"), LocationPoint("Porto", "", "Portugal", "PT", "OPO", 41.1579, -8.6291, False, "", "EU")),
    (("madri", "madrid", "espanha", "mad"), LocationPoint("Madri", "", "Espanha", "ES", "MAD", 40.4168, -3.7038, False, "", "EU")),
    (("barcelona", "bcn"), LocationPoint("Barcelona", "", "Espanha", "ES", "BCN", 41.3874, 2.1686, False, "", "EU")),
    (("paris", "franca", "cdg"), LocationPoint("Paris", "", "França", "FR", "CDG", 48.8566, 2.3522, False, "", "EU")),
    (("roma", "italia", "fco"), LocationPoint("Roma", "", "Itália", "IT", "FCO", 41.9028, 12.4964, False, "", "EU")),
    (("milao", "milan", "mxp"), LocationPoint("Milão", "", "Itália", "IT", "MXP", 45.4642, 9.1900, False, "", "EU")),
    (("londres", "london", "reino unido", "inglaterra", "lhr"), LocationPoint("Londres", "", "Reino Unido", "GB", "LHR", 51.5072, -0.1276, False, "", "EU")),
    (("amsterda", "amsterdam", "holanda", "paises baixos", "ams"), LocationPoint("Amsterdã", "", "Países Baixos", "NL", "AMS", 52.3676, 4.9041, False, "", "EU")),
    (("frankfurt", "alemanha", "fra"), LocationPoint("Frankfurt", "", "Alemanha", "DE", "FRA", 50.1109, 8.6821, False, "", "EU")),
    (("berlim", "berlin", "ber"), LocationPoint("Berlim", "", "Alemanha", "DE", "BER", 52.5200, 13.4050, False, "", "EU")),
    (("zurique", "suica", "zrh"), LocationPoint("Zurique", "", "Suíça", "CH", "ZRH", 47.3769, 8.5417, False, "", "EU")),
    (("dublin", "irlanda", "dub"), LocationPoint("Dublin", "", "Irlanda", "IE", "DUB", 53.3498, -6.2603, False, "", "EU")),
    # --- Ásia, Oriente Médio & Oceania ---
    (("toquio", "tokyo", "japao", "hnd", "nrt"), LocationPoint("Tóquio", "", "Japão", "JP", "HND", 35.6762, 139.6503, False, "", "AS")),
    (("dubai", "emirados arabes", "emirados", "dxb"), LocationPoint("Dubai", "", "Emirados Árabes", "AE", "DXB", 25.2048, 55.2708, False, "", "ME")),
    (("doha", "catar", "qatar", "doh"), LocationPoint("Doha", "", "Catar", "QA", "DOH", 25.2854, 51.5310, False, "", "ME")),
    (("sydney", "australia", "syd"), LocationPoint("Sydney", "", "Austrália", "AU", "SYD", -33.8688, 151.2093, False, "", "OC")),
    (("cidade do cabo", "africa do sul", "cpt"), LocationPoint("Cidade do Cabo", "", "África do Sul", "ZA", "CPT", -33.9249, 18.4241, False, "", "AF")),
)

DEFAULT_ORIGIN = CATALOG_ENTRIES[0][1]  # São Paulo (GRU)

AIRLINES_BY_REGION: dict[str, tuple[str, ...]] = {
    "BR": ("LATAM", "GOL", "Azul"),
    "SA": ("LATAM", "GOL", "Aerolíneas Argentinas", "SKY Airline", "JetSMART", "Copa Airlines"),
    "NA": ("LATAM", "Azul", "American Airlines", "United", "Delta", "Copa Airlines"),
    "EU": ("TAP Air Portugal", "LATAM", "Azul", "Iberia", "Air France", "KLM", "ITA Airways", "Lufthansa", "British Airways"),
    "ME": ("Emirates", "Qatar Airways"),
    "AS": ("Emirates", "Qatar Airways", "ANA", "JAL", "Air France", "LATAM"),
    "OC": ("LATAM", "Qantas", "Emirates"),
    "AF": ("LATAM", "South African Airways", "TAAG"),
}

BUS_OPERATORS_BY_REGION: dict[str, tuple[str, ...]] = {
    "SE": ("Viação Cometa", "Auto Viação 1001", "Águia Branca", "FlixBus", "Buser"),
    "S": ("Viação Catarinense", "Viação Cometa", "Eucatur", "FlixBus", "Buser"),
    "CO": ("Expresso Guanabara", "Gontijo", "Real Expresso", "FlixBus", "Buser"),
    "NE": ("Gontijo", "Expresso Guanabara", "Águia Branca", "Itapemirim/Suzantur"),
    "N": ("Expresso Guanabara", "Eucatur", "Gontijo"),
    "SA": ("Crucero del Norte", "TTL", "Pluma", "EGA"),
}
