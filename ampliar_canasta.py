# La Canasta: proposes extra products for the basket (run by hand, not every day).
#
# The scraper already collects ~20,000 prices a day. This script looks in those files for more
# products of the basket types (the 33 first ones and the ones in NEW_INFO), up to MAX_PER per type and supermarket.
# A product is only proposed if it is clearly that type (strict name + category rules), it was
# in stock almost every day, its name never changed, and its price never jumped 3x in a day.
# Usage: python ampliar_canasta.py            -> writes notas/canasta-propuesta.csv and prints a report
#        python ampliar_canasta.py --apply DATE -> adds the proposal to basket.csv, counting from DATE
#        add "--solo-nuevos" to propose only the kinds added on 1 Dec 2026 (DEC_RULES)
#        add "--desde YYYY-MM-DD" to look only at the days from that date (1 Dec 2026: --apply 2026-12-01 --desde 2026-11-11)
#        python ampliar_canasta.py --limpiar    -> (8 Nov 2026) takes out of basket.csv every product that is a
#            variant (VARIANTS / MUST below), out of stock all of the last week, a beef or chicken price far from
#            the rest of its kind, or listed in notas/sacar-canasta.csv; logs each one with its reason in
#            notas/sacados-canasta.csv; then fills the free places with clean products counting from the start.

import csv, glob, gzip, os, re, sys, unicodedata
from collections import defaultdict

MAX_PER = 10         # products per type and supermarket (the original one included); 5 until 6 Nov 2026
MIN_DAYS_SHARE = 0.85  # in stock on at least 85% of the days
SHOPS = ["Carrefour", "Jumbo", "ChangoMas", "Dia"]


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s)


# type -> (must match in name, must NOT match in name, category must contain one of)
BEEF_NO = r"cerdo|porcin|pollo|cordero|lechon|chivit|wagyu|congel|cocid|rotiser|horno|rostiz|marinad|condiment|ternera|kobe|cerdito"
RULES = {
 "pan_lactal": (r"\blactal\b|pan de molde|pan blanco", r"rallad|pancho|hambur|tostad|budin|sin tacc|sin gluten|brioche|chip|grisin|tapa|pizza|arabe|baguet|artesan|masa madre", ["pan"]),
 "harina_000": (r"\bharina\b.*\b0{3,4}\b|\b0{3,4}\b.*\bharina\b", r"maiz|integral|leudante|pizza|premezcla|mandioca|arroz|almendra|garbanzo|avena|bizcochuel|polenta|coco|sin tacc|sin gluten|leche|pan\b", ["harina"]),
 "arroz": (r"^arroz\b", r"harina|galle|snack|leche|bebida|listo|instant|risott|preparad|barra|alfajor|tortita|crocante|sopa|con |sabor|salsa|integral premium", ["arroz"]),
 "fideos": (r"\bfideo|spaghetti|tallarin|mostachol|tirabuzon|codito|monito|dedalito|penne|moño|mono\b|letrita|cabello de angel|vermicelli|tiburon", r"arroz|sopa|instant|rellen|noqui|lasag|ravio|sorrent|capelet|fresco|integral|sin tacc|sin gluten|legumbre|lenteja|garbanzo|con salsa|vegetal", ["fideo", "pasta", "seca"]),
 "pollo_entero": (r"pollo entero|pollo fresco|^pollo x kg", r"trozad|suprema|pata|muslo|ala\b|pechuga|milanesa|hamburg|nugget|medallon|rebozad|marinad|condiment|caldo|sopa|salchicha|congel", ["pollo", "ave"]),
 "leche": (r"^leche\b", r"polvo|chocolat|cacao|condensad|dulce|vegetal|almendra|coco|soja|avena|lactosa|deslactos|bebe|infantil|crecimiento|fermentad|cultivo|nido|nutri|vitalcrem|proteina|sabor|frutilla|vainilla|banana|cafe|chai|kefir|zero|mas proteina|chocolotad|nesquik|protein|barista|200 ?ml|\b200\b|prebiot|200 ?cc", ["leche"]),
 "manteca": (r"^manteca\b", r"mani|cacao|untable|light|sin sal|ghee|clarificad|vegetal|margarina", ["manteca", "lacteo"]),
 "queso_cremoso": (r"\bcremoso\b|\bcremon\b|port salut|por salut|cuartirolo", r"untable|rallado|crema de queso|azul|light|sin sal|pizza|fundido|lonchas|feteado", ["queso"]),
 "dulce_de_leche": (r"^dulce de leche\b", r"alfajor|galle|helado|bizcoch|oblea|budin|torta|bocadito|tableta|barra|relleno|bombon|chocolate|repostero|light|sin azucar|0%|cero|lactosa", ["dulce"]),
 "huevos": (r"^huevo", r"chocolat|pascua|kinder|codorniz|liquido|pasteuriz|en polvo|deshidrat|sorpresa", ["huevo"]),
 "aceite_girasol": (r"aceite.*girasol|girasol.*aceite", r"aerosol|spray|oliva|mezcla|maiz|soja|alto oleico|\b120\b", ["aceite"]),
 "banana": (r"^banana", r"chips|deshidrat|licuado|yogur|bocadito|helado|snack|liofiliz|chocolate|bañad|banad", ["fruta", "verdu"]),
 "manzana": (r"^manzana", r"jugo|sidra|pure|deshidrat|chips|compota|vinagre|gaseosa|snack|aguas", ["fruta", "verdu"]),
 "papa": (r"^papa\b|^papas\b", r"frita|chips|bast|noisette|pure|congel|snack|rejilla|lays|pay|smile|carita|bocado|kryzpo|pringles", ["verdu", "fruta"]),
 "cebolla": (r"^cebolla", r"frita|deshidrat|crisp|aros|polvo|salsa|sopa|caramel|en escabeche|pickle|picad|escama|congel|verdeo", ["verdu", "fruta"]),
 "tomate": (r"^tomate", r"pure|triturad|salsa|pelad|seco|cubetead|lata|extracto|deshidrat|ketchup|jugo|perita|en conserva|tetra|cherry|cocktail|coctel|amarillo|morado|\braf\b", ["verdu", "fruta"]),
 "azucar": (r"^azucar\b", r"impalpable|mascabo|rubia|edulcor|stevia|sin azucar|light|glas|negra|organica|sobre|sobrecito|terron|caña|morena|integral", ["azucar", "endulz"]),
 "mayonesa": (r"\bmayonesa\b", r"vegana|ketchup|mostaza|savora|aderezo de|alioli|ajo|limon|light|0%|sin huevo|picante|dip|tasty|liviana|oliva|sabor|asado|pesto", ["aderezo", "mayonesa", "salsa"]),
 "pure_tomate": (r"pure de tomate|pure tomate", r"salsa|pizza|con ", ["tomate", "pure", "conserva", "salsa"]),
 "yerba": (r"^yerba", r"cocido|saquit|compuesta|hierb|sabor|naranja|limon|menta|pomelo|serrana|boldo|peperina|energ|mate listo|frutal|cedron|tilo", ["yerba", "infusion"]),
 "cafe": (r"^cafe\b", r"capsula|capuch|capuc|latte|mocca|moka|bombon|leche|chocolat|cafetera|taza|dolce gusto|nespresso|sabor|vainilla|caramel|helado|licor|descafeinado|cappu|frappe|mix|instant 3", ["cafe", "infusion"]),
 "te": (r"^te\b", r"verde|frut|hierb|manzanilla|boldo|tilo|herbal|cedron|peperina|menta|mate cocido|helado|chai|frutos|rojo|limon|jengibre|naranja|canela|durazno|digest|relax|hebras|blend|detox|vainilla|dulce|sueno|zen|bee|ivoty", ["te", "infusion"]),
 "agua": (r"^agua\b", r"sabor|saboriz|tonica|micelar|oxigenad|rosas|colonia|destilad|lavanda|limpia|perfum|termal|bebible|de coco|soda|gasificad|con gas|jabon|desmaquill|levite|manzana|naranja|pomelo|limon", ["agua", "bebida"]),
 "coca_cola": (r"coca.?cola", r"zero|light|sin azucar|cafe|lima|cereza|vainilla|fanta|sprite|liviano|menos azucar", ["gaseosa", "bebida"]),
 "cerveza": (r"^cerveza\b", r"sin alcohol|0,0|0.0|vaso|kit|pack de vasos|copa|gift|caja regalo", ["cerveza", "bebida"]),
 "vino": (r"^vino\b", r"blanco|rosado|espumante|vinagre|cocina|dulce|naranja|cosecha tardia|frizzante|sangria|gasificado|bag in box", ["vino", "bebida"]),
 "detergente": (r"^detergente\b", r"ropa|lavarropas|polvo|pisos|maquina|lavavajilla|automatic|baño|vidrio|multiuso|desengras", ["detergente", "limpieza", "vajilla"]),
 "lavandina": (r"\blavandina\b", r"gel|limpiador|toallita|aerosol|pastilla|desodorante|aditivo|ropa|pisos|baño|cif|mr musculo", ["lavandina", "limpieza"]),
 "jabon_ropa": (r"jabon en polvo|jabon polvo", r"tocador|manos|barra|liquido", ["ropa", "lavado", "jabon"]),
 "shampoo": (r"^shampoo\b", r"acondicionador|kit|pack|seco|perro|mascota|gato|tratamiento|crema de peinar|bebe|baby|2 en 1|repuesto", ["shampoo", "cabello", "capilar"]),
 "pasta_dental": (r"pasta dental|crema dental|dentifrico", r"cepillo|kit|enjuague|hilo|infantil|kids|niño|bebe|blanqueador gel|harry|potter|disney|frozen", ["dental", "bucal", "oral"]),
 "jabon_tocador": (r"^jabon\b.*(tocador|barra)|^jabon de tocador|^jabon\b", r"polvo|ropa|liquido|lavarropas|manos liquido|intimo|bebe|repuesto|en barra para ropa|blanco para ropa|federal", ["jabon", "tocador", "higiene"]),
 "papel_higienico": (r"papel higienico", r"humedo|toallita|pañuelo|rollo de cocina|servilleta", ["papel", "higien"]),
 # ---- added 26 November 2026 (Ramon's OK): 6 more vegetables and 6 more fruits, counting from 1 December ----
 # The base week only had papa, cebolla, tomate, banana and manzana, so one product (onion, -36% in November
 # with the new harvest) moved the whole index. Collected since 6-7 Nov 2026. Fresh produce, often without barcode.
 "lechuga": (r"^lechuga", r"mix|ensalada|semilla|lista|lavada|cortada|baby|bolsa|hidropon|organic", ["verdu", "fruta"]),
 "zanahoria": (r"^zanahoria", r"rallad|baby|jugo|pure|congel|snack|cubo|baston|organic|semilla|torta", ["verdu", "fruta"]),
 "zapallo": (r"^zapallo\b|^calabaza|^anco\b", r"zapallito|pure|congel|cubo|trozad|rallad|semilla|sopa|dulce|rodaja|organic|tarta|pasta|cabutia|kabutia|plancha", ["verdu", "fruta"]),
 "batata": (r"^batata", r"dulce|chips|frita|congel|pure|baston|snack|cubo|organic", ["verdu", "fruta"]),
 "acelga": (r"^acelga", r"congel|tarta|pasta|lista|baby|lavada|organic", ["verdu", "fruta"]),
 "choclo": (r"^choclo", r"lata|congel|crema|desgran|grano|conserva|cremoso|pochoclo|tamal|humita|pastel|sopa|baby|organic|bandeja", ["verdu", "fruta"]),
 "naranja": (r"^naranja", r"jugo|gaseosa|sabor|mermelada|confit|agua|polvo|bebida|pulpa|cascara|esencia|aceite|organic", ["verdu", "fruta"]),
 "limon": (r"^limon", r"jugo|gaseosa|sabor|bebida|agua|aceite|pimienta|esencia|polvo|organic|sutil|exprimid", ["verdu", "fruta"]),
 "mandarina": (r"^mandarina", r"jugo|gaseosa|sabor|agua|polvo|organic", ["verdu", "fruta"]),
 "frutilla": (r"^frutilla", r"mermelada|yogur|congel|helado|sabor|jugo|deshidrat|confit|gelatina|crema|banad|chocolate|licor|pulpa|bocadito|leche|organic", ["verdu", "fruta"]),
 "pera": (r"^pera\b|^peras\b", r"jugo|lata|almibar|deshidrat|sabor|pure|mermelada|sidra|organic", ["verdu", "fruta"]),
 "uva": (r"^uva\b|^uvas\b", r"pasa|jugo|vino|mosto|sabor|gaseosa|deshidrat|semilla|organic", ["verdu", "fruta"]),
 # ---- added 6 November 2026: beef (INDEC 112100), yoghurt, biscuits and chicken supremas ----
 # Beef: fresh cuts only (the "carne vacuna" or butcher's aisle, never frozen, cooked, pork, lamb or wagyu).
 "asado": (r"^asado\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "vacio": (r"^(bife de )?vacio\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "nalga": (r"^(tapa de )?nalga\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "carne_picada": (r"^(carne )?picada\b", BEEF_NO + r"|hamburg|mix", ["carne vacuna", "carniceria", "carnes/"]),
 "milanesa_carne": (r"^milanesas? (de )?(nalga|cuadrada|bola de lomo|peceto|carne|novill)", BEEF_NO + r"|pollo|soja|merluza|pescado|vegetal|legumbre|sin gluten|sin tacc|not|lenteja|arveja|calabaza", ["carne vacuna", "carniceria", "carnes/", "milanesas"]),
 "cuadril": (r"^(colita de )?cuadril\b|^colita\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "cortes_magros": (r"^(bola de lomo|cuadrada|peceto)\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "bifes": (r"^bife (de chorizo|angosto|ancho)\b", BEEF_NO, ["carne vacuna", "carniceria", "carnes/"]),
 "roast_paleta": (r"^(roast beef|paleta)\b", BEEF_NO + r"|cocida|jamon", ["carne vacuna", "carniceria", "carnes/"]),
 "yogur": (r"^yogur", r"helado|congel|postre|cereal|granola|alfajor|barra|galleta|snack|chocolate|bocadito|fruta seca|sin lactosa|vegetal|almendra|coco|soja|kefir|mascota|perro|gato", ["yogur", "lacteo"]),
 "galletitas": (r"^galletitas?\b", r"perro|gato|mascota|sin tacc|sin gluten|arroz|surtid|pack|x ?\d+ ?(u|un|paq)|caja|lata|navide|regalo|helado", ["galletit", "desayuno", "almacen"]),
 "suprema": (r"^supremas? (de )?pollo\b", r"rebozad|congel|milanesa|napolitana|rellen|cocid|nugget|apanad|empanad", ["pollo", "carniceria", "carnes/", "milanesas"]),
}
# ---- added 1 December 2026 (Ramon's OK, 30 Nov: "count everything we possibly can"), counting from 1 December ----
# Every kind the daily collection already searched that clearly belongs to one of the INDEC groups we have a weight
# for. Pork, cold cuts, sausages and fish are left out: their INDEC groups have no weight in weights.csv yet.
DEC_BEEF_CATS = ["carne vacuna", "carniceria", "carnes/"]
DEC_LEG = ["legumbre", "conserva", "enlatad", "almacen"]
DEC_RULES = {
 # Bread and cereals (INDEC 111000)
 "polenta": (r"^polenta\b", r"espinaca|crema|salsa|sabor|con leche|sin tacc|sin gluten|box|mama cocina|vegetal|queso|organic", ["harina", "polenta"]),
 "pan_rallado": (r"^pan rallado\b", r"sin gluten|libre de gluten|sin tacc|saboriz|condiment|integral|rebozador|panko|fortificad|vitamina", ["harina", "panific", "rallado"]),
 "tostadas": (r"^tostadas?\b", r"arroz|sin tacc|sin gluten|libre|light|semilla|multicereal|integral|salvado|sarraceno|maiz|dulce|sin sal|finas|gluten|keto", ["tostad", "desayuno", "galletit"]),
 "avena": (r"^avena\b", r"box|chips|almendra|galle|barra|bebida|leche|sin tacc|sin gluten|organic|con |sabor|salvado|harina|instant", ["harina", "desayuno", "cereal", "avena"]),
 "tapas_empanadas": (r"^tapas? (para |de )?empanadas?\b", r"hojald|libre|tin tacc|copetin|mini|integral|sin tacc|sin gluten|semilla|arabe|hojaldre|light|balance|espinaca", ["tapas", "pastas"]),
 "tapas_tarta": (r"^tapas? (para |de )?(tarta|pascualina)s?\b", r"hojald|libre|tin tacc|integral|sin tacc|sin gluten|semilla|espinaca|balance|light|hojaldre", ["tapas", "pastas"]),
 "prepizza": (r"^prepizzas?\b", r"premezcla|salvado|integral|sin tacc|sin gluten|tomate|muzzarella|queso|congel|veneziana", ["panader", "pizza", "panific"]),
 "ravioles": (r"^ravioles\b", r"sin tacc|sin gluten|chino|congel|integral|vegan|salmon|osobuco|ossobuco|cordero|hongo|sorrentino|calabaza", ["pasta", "tapas"]),
 "noquis": (r"^noquis\b", r"premezcla|sin tacc|sin gluten|integral|calabaza|espinaca|rellen|remolacha|batata", ["pasta", "tapas"]),
 "pan_hamburguesa": (r"^pan (de |para )?hamburguesas?\b", r"briosh|gourmet|brioche|sin gluten|sin tacc|integral|papa|semilla|sesamo|keto|negro|mini|elab", ["panader", "panific"]),
 "pan_pancho": (r"^pan (de |para )?(super )?panchos?\b", r"brioche|sin gluten|sin tacc|integral|papa|semilla|keto|mini|elab", ["panader", "panific"]),
 "pan_frances": (r"^pan frances\b", r"schar|integral|sin tacc|sin gluten|pillsbury|congel|semilla|salvado|100 ?gr", ["panader", "panific"]),
 # Beef (INDEC 112100: fresh, frozen or semi-prepared beef)
 "matambre": (r"^(medio )?matambre\b", BEEF_NO + r"|arrollad|polymat|pesto|relleno|cocid|verdeo", DEC_BEEF_CATS),
 "osobuco": (r"^osobuco\b", BEEF_NO, DEC_BEEF_CATS),
 "lomo": (r"^lomo\b", BEEF_NO + r"|feteado|horneado|ahumad|medallon", DEC_BEEF_CATS),
 "entrana": (r"^(centro de )?entrana\b", BEEF_NO, DEC_BEEF_CATS),
 "falda": (r"^falda\b", BEEF_NO + r"|dama|nina|jean|corta|lycra", DEC_BEEF_CATS),
 "hamburguesas": (r"^hamburguesas?\b", r"pollo|cerdo|soja|vegetal|vegan|pescado|merluza|lenteja|garbanzo|quinoa|\bnot\b|pan |set |mix|espinaca|calabaza|arveja|legumbre|queso|cheddar|pavo|light|rellen", ["hamburg"]),
 # Chicken (INDEC 112200)
 "pata_muslo": (r"^pata ?muslos?\b", r"congel|rebozad|marinad|condiment|sin hueso|deshuesad|rotiser|cocid|nugget|sin piel", ["pollo", "ave", "granja"]),
 "milanesa_pollo": (r"^milanesas? (de )?pollo\b", r"sin tacc|sin gluten|rellen|napolitana|cocid|rotiser|soja|vegetal|congel|light", ["pollo", "carnes/", "milanesa", "listos"]),
 # Dairy and eggs (INDEC 115000)
 "muzzarella": (r"^(queso )?(muzzarella|mozzarella)\b", r"sin lactosa|light|vegan|baston|fundido|rallad|feteado|fetas|bufala|bocconcin|sabor|ahumad|untable|pizza|reducid", ["queso"]),
 "queso_rallado": (r"^queso (reggianito |parmesano |sardo )?rallado\b", r"light|sin lactosa|vegan|hebras|combo|sabor", ["queso"]),
 "ricota": (r"^ricott?a\b", r"menos grasa|crema|sodio|light|sin lactosa|vegan|ravio|tarta|canelon|panzott|torta|semigrasa|descrem|magra|baja", ["queso", "tapas", "pastas", "lacteo"]),
 "queso_untable": (r"^queso untable\b", r"salmon|gruyere|balance|sabor|light|azul|cabra|jamon|salame|fontina|ahumad|cheddar|blue|roquefort|hierbas|sin lactosa|vegan|0%|descrem|livian|ciboulette|cebolla|pimient|aceituna|reducid", ["queso"]),
 "crema_leche": (r"^crema (de leche|doble|para batir)\b", r"sin lactosa|light|vegan|vegetal|chantilly|aerosol|sabor|helado|reducid", ["crema", "lacteo"]),
 "leche_polvo": (r"^leche (entera )?(en )?polvo\b", r"infantil|bebe|etapa|\bnan\b|nidina|nido|crecim|optipro|nutri|fortigrow|prebio|vital|descrem|lactosa|protein|kids|forti|sabor|chocolat", ["leche", "desayuno", "lacteo", "almacen"]),
 "provoleta": (r"^(queso )?provolet", r"hierbas|condiment|ahumad|bufala|pimient|mini|oregano|sabor|tostex|cintitas", ["queso"]),
 # Oils (INDEC 114000)
 "aceite_oliva": (r"^aceite de oliva\b", r"aerosol|spray|saboriz|sabor|ajo|limon|albahaca|romero|trufa|organic|mezcla|blend|papas", ["aceite"]),
 # Fruit (INDEC 116000)
 "palta": (r"^paltas?\b", r"pulpa|snack|salsa|dip|shampoo|crema|peluche|aceite|guacamol|sabor|organic", ["fruta", "verdu"]),
 # Vegetables, tubers and pulses (INDEC 117000)
 "zapallito": (r"^zapallitos?\b", r"tarta|tartin|rellen|semilla|organic|congel|elaborac", ["verdu", "fruta"]),
 "morron": (r"^(pimiento )?morron|^pimientos? (rojo|verde)", r"caracas|entero|\d+ ?grs?\b|lata|conserva|asado|en tiras|aceituna|fideo|pizza|frasco|pimenton|deshidrat|en aceite|organic|escabeche", ["verdu", "fruta"]),
 "ajo": (r"^ajos?\b", r"echalote|deshidrat|picado|polvo|en pasta|sal |sabor|negro|molido|granulad|pasta|aceite|crema|frasco|organic", ["verdu", "fruta"]),
 "espinaca": (r"^espinacas?\b", r"acelga|congel|deshidrat|bocadit|medallon|fideo|tarta|pasta|crema|organic|baby|lista|lavada", ["verdu", "fruta"]),
 "pepino": (r"^pepinos?\b", r"barril|frasco|vinagre|mini|organic|pickle|conserva", ["verdu", "fruta"]),
 "berenjena": (r"^berenjenas?\b", r"aceite|napolitana|babaganush|pure|mini|frasco|escabeche|conserva|semilla|organic|rellen|pimiento", ["verdu", "fruta"]),
 "brocoli": (r"^brocoli\b", r"congel|tarta|medallon|organic", ["verdu", "fruta"]),
 "tomate_perita": (r"^tomates? perita\b", r"lata|cubetead|triturad|pelad|desecad|seco|mitades|conserva|organic|cherry|pure|salsa", ["verdu", "fruta"]),
 "legumbres": (r"^(garbanzos?|porotos?|arvejas?|lentejas?)\b", r"premezcla|falafel|hummus|harina|snack|sopa|guiso|medallon|tostad|organic|con |sabor|refried|frito|salsa|chili|mung|soja|germinad|confitad|chocolat|mix|crema|congel|zanahoria|jardinera|pasta|fideo|plato", DEC_LEG),
 # Sugar, sweets, chocolate (INDEC 118000)
 "mermelada": (r"^mermelada\b", r"light|diet|sin azucar|reducid|0%|zero|stevia|organic|artesanal|saint dalfour", ["mermelad", "dulce", "desayuno"]),
 "miel": (r"^miel\b", r"mani|contenedor|organic|con |sabor|propoleo|caramel|whisky|barbacoa|granola|panal|melero|dispensador", ["miel", "dulce", "desayuno", "mermelad", "endulz"]),
 "dulce_membrillo": (r"^dulce de membrillo\b", r"nuec|naranja|light|diet|sin azucar|reducid|0%", ["dulce", "membrillo", "fiambre", "queso"]),
 "alfajor": (r"^alfajor(es)?\b", r"arroz|sin tacc|sin gluten|light|vegan|keto|proteic|sin azucar|pack|x ?\d|\d+ ?(u|un|uni|unidades)\b|caja|regalo|maicena|mini|surtid", ["golosin", "alfajor", "chocolat"]),
 "edulcorante": (r"^edulcorante\b", r"xilitol|organic|eritritol|monk", ["endulz", "azucar", "edulcor", "desayuno"]),
 # Coffee, tea, yerba and cocoa (INDEC 121100)
 "cacao": (r"^cacao\b", r"amargo|organic|sin tacc|nibs|manteca|pasta|sin azucar|light|\d0 ?%|crema|snack|cookies|puro", ["cacao", "desayuno", "chocolat"]),
 # Other food (INDEC 119000)
 "sal": (r"^sal (fina|gruesa)\b", r"light|diet|hierba|grill|saboriz|sabor|marina|rosa|parrill|sodio|potasio|\bdeli\b|25 ?kg", ["sal", "condiment", "especia"]),
 "pimienta": (r"^pimienta (negra|blanca)\b", r"grano|molinillo|limon|sal |mix|verde|rosa|cayena|organic", ["condiment", "especia", "sal"]),
 "vinagre": (r"^vinagre de (alcohol|vino)\b", r"concentrad|balsam|manzana|organic|frambuesa|jerez|modena|aceto|sin tacc|saboriz", ["vinagre", "aceite", "aderezo"]),
 "ketchup": (r"^(salsa )?ketchup\b", r"picante|honey|sin azucar|light|zero|snack|sabor|mostaza|barbacoa|bbq", ["aderezo", "salsa", "ketchup"]),
 "mostaza": (r"^mostaza\b", r"livian|alemana|antigua|miel|sin sal|ahumad|dijon|picante|light|sabor|almohad|grano", ["aderezo", "salsa", "mostaza"]),
 "caldo": (r"^caldos?\b", r"sodio|balance|liquido|organic|sin sal|light|sopa|gelatina|hongo|champi|deshidrat|bajo|reducid", ["caldo", "sopa"]),
 "aceitunas": (r"^aceitunas? (verdes?|negras?)\b", r"livian|ajo|rellen|rodaja|descarozad|pate|morron|anchoa|con |picante|organic|griega|kalamata|sabor|en aceite", ["conserva", "enlatad", "aceituna", "encurtido"]),
 "papas_fritas": (r"^papas fritas\b", r"sabor|congel|baston|oliva|provoleta|queso|ketchup|ondulad|pimienta|limon|ajo|cebolla|crema|picante|bbq|barbacoa|jamon|light|horneada|sin sal|nativa|batata|kettle|rejilla", ["snack", "picada"]),
 "chimichurri": (r"^(salsa )?chimichurri\b", r"picante|sabor|mostaza|sin sal|organic", ["aderezo", "condiment", "salsa", "especia"]),
 # Water, soft drinks and juice (INDEC 121200)
 "jugo": (r"^jugos?\b", r"tang|\d+ ?grs?\b|ades|soja|polvo|isoton|exprim|juguera|concentrad|sin azucar|light|zero|vino|exprimid|organic|kombucha|detox|smoothie|gatorade|energ|cero", ["jugo"]),
 "jugo_polvo": (r"^jugos? en polvo\b", r"light|clight|sin azucar|zero|diet|terere|cero", ["jugo", "polvo"]),
 "soda": (r"^soda\b", r"caustica|stereo|sodastream|maquina|cilindro|gasificador|botella|bicarbonat|limon|sabor", ["agua", "soda", "bebida", "gaseosa"]),
 "agua_saborizada": (r"^agua saborizada\b", r"cero|sin azucar|zero|light|0%", ["agua", "bebida"]),
 "sprite": (r"\bsprite\b", r"combo|duo|coca|zero|sin azucar|light|vaso|six pack|pack|x ?\d+ ?(u|un)\b|lata", ["gaseosa", "bebida"]),
 # Alcoholic drinks (INDEC 122000)
 "fernet": (r"^(aperitivo )?fernet\b", r"pomelo|cola|473|menta|kit|vaso|estuche|espuma|combo|galletit|\+|blend|gift|regalo|lata", ["aperitiv", "fernet", "bebida"]),
 "vino_blanco": (r"^vino blanco\b", r"dulce|tardi|espumante|rosado|frizzante|cocina|bag in box|gasificado|naranja", ["vino", "bebida", "bodega"]),
 # Cleaning products (INDEC 461100)
 "suavizante": (r"^suavizante\b", r"bebe|baby|aerosol|capsul|kit|pack|combo|\+", ["ropa"]),
 "limpiador_piso": (r"^limpiador\b.*\bpisos?\b", r"madera|vinilic|plastific|flotant|porcelanat|cera|repuesto|aerosol|mopa|toallit|concentrad", ["piso", "limpieza"]),
 "esponja": (r"^esponjas?\b", r"calzado|maquillaje|auto|bano|corporal|bebe|cuerpo|exfoli|metal|inoxid|acero|facial|ducha|wassington|brillo", ["limpieza"]),
 "bolsas_residuos": (r"^bolsas? (de |para )?residuos\b", r"perfum|aroma|sabor|limon|lavanda|biodegrad|compostab|consorcio|camiseta", ["limpieza", "bolsa"]),
 "rollo_cocina": (r"^rollos? (de )?cocina\b", r"gratis|\+|promo|ahorro", ["limpieza", "papel", "rollo"]),
 # Personal care (no INDEC weight yet: followed, not in the headline number)
 "desodorante": (r"^desodorante\b", r"ambiente|pies|\bpie\b|inodoro|calzado|auto|bebe|intimo|perfume|mascota", ["desodorante", "antitransp"]),
 "panales": (r"^panales\b", r"nadar|splash|adulto|toallit|mascota|perro", ["panal", "bebe"]),
}
RULES.update(DEC_RULES)
DEC_INFO = {
 "polenta": ("Polenta", "Bread and cereals"), "pan_rallado": ("Breadcrumbs", "Bread and cereals"),
 "tostadas": ("Toasts", "Bread and cereals"), "avena": ("Oats", "Bread and cereals"),
 "tapas_empanadas": ("Empanada pastry", "Bread and cereals"), "tapas_tarta": ("Tart pastry", "Bread and cereals"),
 "prepizza": ("Pizza base", "Bread and cereals"), "ravioles": ("Ravioli", "Bread and cereals"), "noquis": ("Gnocchi", "Bread and cereals"),
 "pan_hamburguesa": ("Burger buns", "Bread and cereals"), "pan_pancho": ("Hot dog buns", "Bread and cereals"),
 "pan_frances": ("French bread (pan francés)", "Bread and cereals"),
 "matambre": ("Beef flank steak (matambre)", "Beef"), "osobuco": ("Beef shank (osobuco)", "Beef"),
 "lomo": ("Beef tenderloin (lomo)", "Beef"), "entrana": ("Skirt steak (entraña)", "Beef"), "falda": ("Beef plate (falda)", "Beef"),
 "hamburguesas": ("Beef burgers", "Beef"),
 "pata_muslo": ("Chicken leg (pata muslo)", "Chicken"), "milanesa_pollo": ("Chicken milanesas", "Chicken"),
 "muzzarella": ("Mozzarella", "Dairy and eggs"), "queso_rallado": ("Grated cheese", "Dairy and eggs"),
 "ricota": ("Ricotta", "Dairy and eggs"), "queso_untable": ("Cream cheese spread", "Dairy and eggs"),
 "crema_leche": ("Cream", "Dairy and eggs"), "leche_polvo": ("Powdered milk", "Dairy and eggs"), "provoleta": ("Provoleta cheese", "Dairy and eggs"),
 "aceite_oliva": ("Olive oil", "Oils"), "palta": ("Avocado", "Fruit"),
 "zapallito": ("Round courgette (zapallito)", "Vegetables"), "morron": ("Bell pepper", "Vegetables"), "ajo": ("Garlic", "Vegetables"),
 "espinaca": ("Spinach", "Vegetables"), "pepino": ("Cucumber", "Vegetables"), "berenjena": ("Aubergine", "Vegetables"),
 "brocoli": ("Broccoli", "Vegetables"), "tomate_perita": ("Plum tomato (perita)", "Vegetables"),
 "legumbres": ("Pulses (chickpeas, beans, peas, lentils)", "Vegetables"),
 "mermelada": ("Jam", "Sugar and sweets"), "miel": ("Honey", "Sugar and sweets"), "dulce_membrillo": ("Quince paste", "Sugar and sweets"),
 "alfajor": ("Alfajor", "Sugar and sweets"), "edulcorante": ("Sweetener", "Sugar and sweets"),
 "cacao": ("Cocoa", "Coffee, tea and yerba"),
 "sal": ("Salt", "Other food"), "pimienta": ("Pepper", "Other food"), "vinagre": ("Vinegar", "Other food"),
 "ketchup": ("Ketchup", "Other food"), "mostaza": ("Mustard", "Other food"), "caldo": ("Stock cubes", "Other food"),
 "aceitunas": ("Olives", "Other food"), "papas_fritas": ("Crisps", "Other food"), "chimichurri": ("Chimichurri", "Other food"),
 "jugo": ("Juice", "Water and soft drinks"), "jugo_polvo": ("Powdered juice", "Water and soft drinks"), "soda": ("Soda water", "Water and soft drinks"),
 "agua_saborizada": ("Flavoured water", "Water and soft drinks"), "sprite": ("Lemon-lime soda (Sprite)", "Water and soft drinks"),
 "fernet": ("Fernet", "Alcoholic drinks"), "vino_blanco": ("White wine", "Alcoholic drinks"),
 "suavizante": ("Fabric softener", "Cleaning products"), "limpiador_piso": ("Floor cleaner", "Cleaning products"),
 "esponja": ("Sponges", "Cleaning products"), "bolsas_residuos": ("Bin bags", "Cleaning products"), "rollo_cocina": ("Kitchen roll", "Cleaning products"),
 "desodorante": ("Deodorant", "Personal care"), "panales": ("Nappies", "Personal care"),
}
PRODUCE_NEW = {"lechuga", "zanahoria", "zapallo", "batata", "acelga", "choclo",
               "naranja", "limon", "mandarina", "frutilla", "pera", "uva"}
FRESH = PRODUCE_NEW | {"asado", "vacio", "nalga", "carne_picada", "milanesa_carne", "cuadril", "cortes_magros", "bifes", "roast_paleta", "suprema"}
# product type and category for the types that are new to the basket
NEW_INFO = {
 "lechuga": ("Lettuce", "Vegetables"), "zanahoria": ("Carrot", "Vegetables"), "zapallo": ("Squash (zapallo, calabaza)", "Vegetables"),
 "batata": ("Sweet potato", "Vegetables"), "acelga": ("Chard", "Vegetables"), "choclo": ("Sweetcorn (choclo)", "Vegetables"),
 "naranja": ("Orange", "Fruit"), "limon": ("Lemon", "Fruit"), "mandarina": ("Mandarin", "Fruit"),
 "frutilla": ("Strawberry", "Fruit"), "pera": ("Pear", "Fruit"), "uva": ("Grape", "Fruit"),
 "asado": ("Beef ribs (asado)", "Beef"), "vacio": ("Beef flank (vacío)", "Beef"), "nalga": ("Beef round (nalga)", "Beef"),
 "carne_picada": ("Minced beef", "Beef"), "milanesa_carne": ("Beef milanesas", "Beef"), "cuadril": ("Beef rump (cuadril)", "Beef"),
 "cortes_magros": ("Lean cuts (bola de lomo, cuadrada, peceto)", "Beef"), "bifes": ("Beef steaks (bife de chorizo, ancho)", "Beef"),
 "roast_paleta": ("Roast beef and paleta", "Beef"), "yogur": ("Yoghurt", "Dairy and eggs"), "galletitas": ("Biscuits", "Bread and cereals"),
 "suprema": ("Chicken breast fillet (suprema)", "Chicken"),
}
NEW_INFO.update(DEC_INFO)
DEC_PRODUCE = {"palta", "zapallito", "morron", "ajo", "espinaca", "pepino", "berenjena", "brocoli", "tomate_perita"}
DEC_FRESH = DEC_PRODUCE | {"pan_frances", "matambre", "osobuco", "lomo", "entrana", "falda", "pata_muslo", "milanesa_pollo"}
FRESH |= DEC_FRESH
CHICKEN = {"suprema", "pata_muslo", "milanesa_pollo"}  # chicken comes from the chicken aisle (the beef-aisle rule does not apply)
NOT_BEEF_AISLE = DEC_PRODUCE | {"pan_frances"}       # fresh but not meat: the meat-aisle rule does not apply either
ALLOW_FROZEN = {"hamburguesas"}                       # INDEC 112100 includes frozen and semi-prepared beef

# ---- added 8 November 2026 (weekly audit): variants that are NOT the basic product of their kind ----
# Light, skimmed, flavoured, wholegrain, frozen, other varieties. Checked on new products AND on the
# products already in the basket (--limpiar). Each kind keeps the basic product its first products were.
VARIANTS = {
 "leche": r"descrem|livian|semi ?descrem|parc\.? ?descrem|parcialmente|\b[012] ?%|light|reducid",
 "pan_lactal": r"salvado|semilla|integral|multicereal|centeno|avena|light|\blino\b|chia|cereal|sin sal|proteic",
 "arroz": r"integral|organic|yamani|basmati|jazmin|carnaroli|arborio|risott|negro|salvaje|sushi|gourmet|con vegetales",
 "pollo_entero": r"congel",
 "cafe": r"con azucar|saquit|descafein",
 "te": r"earl|gr[ae]y\b|english|ingles|breakfast|aromatiz|saboriz|\brojo\b|verde",
 "yerba": r"livian|suave|organic|barbacua|despalad|sin palo|compuesta|\bmiel\b|cbse|menta|naranja|limon|pomelo|hierba|boldo|peperina|coco|saboriz",
 "dulce_de_leche": r"diet|reducid|aireado|sin lactosa|light|sin azucar",
 "cerveza": r"\broja\b|negra|stout|\bipa\b|\bapa\b|scotch|\bbock\b|porter|\bmiel\b|honey|\bred\b|black|amber|ambar|trigo|frutal|sabor",
 "manzana": r"verde|granny|gran smith|pink|fuji|gala\b|\bud\.?$|\bud\b|x un\b|unidad|organic",
 "banana": r"x un\b|\bun\.?$|unidad|organic|baby|bebe",
 "tomate": r"perita|racimo|organic",
 "papa": r"\broja\b|\bmini\b|primor|organic|baby",
 "aceite_girasol": r"organic|omega|alto oleico",
 "lavandina": r"lavanda|citric|floral|aroma|perfum|glaciar|pureza|fresh|concentrad",
 "yogur": r"griego|prote|pro\+|danonino|deslactos|sin lactosa|cereal|zero|descrem|light|balance|probiot|sabor (?!natural)|frutilla|vainilla|banana|durazno|anana|arandano|multifruta|tiramisu|frutos",
}
# fresh produce (26 Nov 2026): never canned, cooked, dried or packaged-brand versions
PRODUCE_NO = r"mitades|desecad|cocid|al vacio|almibar|bonduelle|arcor|campagnola|cuisine|gentleman|hidrop|\blata\b|rocky|amarillo entero|extra fina"
for _t in PRODUCE_NEW | DEC_PRODUCE:
    VARIANTS[_t] = PRODUCE_NO
# the name MUST say this (yoghurt: plain only)
MUST = {"yogur": r"\bnatural\b"}
# beef and chicken sold by weight: a price far from the rest of its kind is a wrong or stale price
PRICE_CHECK = {"asado", "vacio", "nalga", "carne_picada", "milanesa_carne", "cuadril", "cortes_magros",
               "bifes", "roast_paleta", "suprema", "pollo_entero"}
PRICE_LOW, PRICE_HIGH = 0.45, 2.3   # times the median price of the kind (all four shops)
LAST_WEEK_MIN_IN_STOCK = 1          # a basket product out of stock all of the last 7 days goes out (dead)


def is_variant(t, name):
    n = norm(name)
    return bool((t in VARIANTS and re.search(VARIANTS[t], n)) or (t in MUST and not re.search(MUST[t], n)))


def load_days():
    days = {}
    for path in sorted(glob.glob("data/????-??-??.csv.gz")):
        d = os.path.basename(path)[:10]
        with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
            days[d] = {(r["shop"], r["sku_id"]): r for r in csv.DictReader(f) if r["shop"] in SHOPS}
    return days


def in_stock_prices(days, dates, k):
    out = []
    for d in dates:
        h = days[d].get(k)
        if h and h["available"] == "True" and float(h["price"] or 0) > 0:
            out.append(float(h["price"]))
    return out


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2) if n else None


def kind_medians(basket, days, dates):
    """median price of each PRICE_CHECK kind, over the basket products of the four shops"""
    per = defaultdict(list)
    for r in basket:
        if r["type_id"] in PRICE_CHECK:
            p = in_stock_prices(days, dates, (r["shop"], r["sku_id"]))
            if p:
                per[r["type_id"]].append(median(p))
    return {t: median(v) for t, v in per.items()}


def price_out_of_range(t, prices, med):
    if t not in PRICE_CHECK or not prices or not med.get(t):
        return False
    m = median(prices) / med[t]
    return m < PRICE_LOW or m > PRICE_HIGH


def propose(basket, days, dates, banned):
    have = {(r["shop"], r["sku_id"]) for r in basket}
    count = defaultdict(int)
    info = {}
    for r in basket:
        count[(r["type_id"], r["shop"])] += 1
        info[r["type_id"]] = (r["product_type"], r["category"])
    for t, v in NEW_INFO.items():
        info.setdefault(t, v)
    med = kind_medians(basket, days, dates)
    # every product seen in the period
    seen = {}
    for d in dates:
        for k, r in days[d].items():
            seen.setdefault(k, r)
    ean_shops = defaultdict(set)
    for kk, vv in seen.items():
        ean_shops[vv["ean"]].add(kk[0])
    cands = defaultdict(list)  # (type, shop) -> [(score, row)]
    for k, r in seen.items():
        if k in have or k in banned:
            continue
        name, cat = norm(r["name"]), norm(r["category"])
        if "congelad" in cat and not any(re.search(RULES[t][0], name) for t in ALLOW_FROZEN):
            continue  # frozen food is never one of the basket types (except frozen beef burgers, from 1 Dec 2026)
        matches = [t for t, (inc, exc, cats) in RULES.items()
                   if re.search(inc, name) and not re.search(exc, name) and any(c in cat for c in cats)]
        if len(matches) != 1:
            continue  # unclear: fits no type or more than one
        t = matches[0]
        if is_variant(t, r["name"]):
            continue  # light, flavoured, wholegrain, other variety...
        if t in FRESH and t not in CHICKEN and t not in NOT_BEEF_AISLE and re.search(r"cerdo|porcin|pollo|cordero|lechon|congel|rotiser|elaboracion|especiales", cat):
            continue  # beef only from the beef aisle (Dia sells "vacio" of pork in its pork aisle)
        hist = [days[d].get(k) for d in dates]
        ps = in_stock_prices(days, dates, k)
        if len(ps) < MIN_DAYS_SHARE * len(dates):
            continue
        if len(in_stock_prices(days, dates[-7:], k)) < 6:
            continue  # must be in stock in the last week too
        if len({h["name"] for h in hist if h}) > 1:
            continue  # the name changed: maybe a different product
        if any(b / a > 3 or b / a < 1 / 3 for a, b in zip(ps, ps[1:])):
            continue
        if price_out_of_range(t, ps, med):
            continue  # beef/chicken price far from the rest of its kind
        if (not r["ean"] or not r["ean"].isdigit()) and t not in FRESH:
            continue  # packaged goods need a barcode; fresh meat sold by weight often has none (the shop's own code is enough)
        cands[(t, k[0])].append((len(ps), len(ean_shops[r["ean"]]) if r["ean"] else 0, r))
    added = []
    for (t, s), lst in sorted(cands.items()):
        room = MAX_PER - count[(t, s)]
        lst.sort(key=lambda x: (-x[0], -x[1], x[2]["name"]))
        for n, sw, r in lst[:max(0, room)]:
            added.append({"type_id": t, "product_type": info[t][0], "category": info[t][1], "shop": s,
                          "sku_id": r["sku_id"], "ean": r["ean"], "name": r["name"], "from_date": ""})
    return added, count


def clean(basket, days, dates):
    """products already in the basket that must go out, with the reason (in Spanish, for Ramon)"""
    manual = {}
    if os.path.exists("notas/sacar-canasta.csv"):
        for r in csv.DictReader(open("notas/sacar-canasta.csv", encoding="utf-8")):
            manual[(r["shop"], str(r["sku_id"]))] = r["reason"]
    med = kind_medians(basket, days, dates)
    out = {}
    for r in basket:
        k, t = (r["shop"], r["sku_id"]), r["type_id"]
        ps = in_stock_prices(days, dates, k)
        if k in manual:
            out[k] = manual[k]
        elif is_variant(t, r["name"]):
            out[k] = "variante (light, saborizado, integral, otra variedad u otro producto que el básico del tipo)"
        elif len(in_stock_prices(days, dates[-7:], k)) < LAST_WEEK_MIN_IN_STOCK:
            out[k] = f"sin stock la mayor parte de la última semana ({dates[-7]} a {dates[-1]})"
        elif price_out_of_range(t, ps, med):
            out[k] = f"precio ${median(ps):,.0f} muy lejos del resto del tipo (mediana ${med[t]:,.0f}): precio dudoso o viejo"
    return out


def write_basket(rows):
    cols = ["type_id", "product_type", "category", "shop", "sku_id", "ean", "name", "from_date"]
    with open("basket.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n", extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def main():
    basket = list(csv.DictReader(open("basket.csv", encoding="utf-8")))
    days = load_days(); dates = sorted(days)
    if "--desde" in sys.argv:  # only look at the days from this date (1 Dec 2026: from 11 Nov, when every search had run for weeks)
        since = sys.argv[sys.argv.index("--desde") + 1]
        dates = [d for d in dates if d >= since]
    banned = set()
    if len(sys.argv) >= 2 and sys.argv[1] == "--limpiar":
        out = clean(basket, days, dates)
        today = dates[-1]
        log_new = not os.path.exists("notas/sacados-canasta.csv")
        with open("notas/sacados-canasta.csv", "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            if log_new:
                w.writerow(["date", "type_id", "shop", "sku_id", "name", "reason"])
            for r in basket:
                k = (r["shop"], r["sku_id"])
                if k in out:
                    w.writerow([today, r["type_id"], r["shop"], r["sku_id"], r["name"], out[k]])
        banned = set(out)
        if os.path.exists("notas/sacados-canasta.csv"):
            banned |= {(r["shop"], r["sku_id"]) for r in csv.DictReader(open("notas/sacados-canasta.csv", encoding="utf-8"))}
        kept = [r for r in basket if (r["shop"], r["sku_id"]) not in out]
        print(f"Out of the basket: {len(out)} of {len(basket)}.")
        added, count = propose(kept, days, dates, banned)
        for a in added:
            print("  in :", a["type_id"], a["shop"], a["sku_id"], a["name"])
        write_basket(kept + added)
        print(f"basket.csv now has {len(kept) + len(added)} products ({len(added)} new, all counting from the start).")
        return
    if os.path.exists("notas/sacados-canasta.csv"):
        banned = {(r["shop"], r["sku_id"]) for r in csv.DictReader(open("notas/sacados-canasta.csv", encoding="utf-8"))}
    added, count = propose(basket, days, dates, banned)
    if "--solo-nuevos" in sys.argv:  # 1 Dec 2026: only the kinds added that day (the older kinds stay as they are)
        added = [a for a in added if a["type_id"] in DEC_RULES]
    if added:
        with open("notas/canasta-propuesta.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(added[0].keys())); w.writeheader(); w.writerows(added)
    tot = defaultdict(int)
    for a in added: tot[(a["type_id"], a["shop"])] += 1
    print(f"{len(dates)} days ({dates[0]} to {dates[-1]}). Proposed: {len(added)} new products.")
    for t in RULES:
        print(f"{t:16} " + "  ".join(f"{s[:4]} {count[(t,s)]}+{tot[(t,s)]}" for s in SHOPS))
    if len(sys.argv) >= 3 and sys.argv[1] == "--apply":
        start = sys.argv[2]
        for a in added: a["from_date"] = start
        write_basket(basket + added)
        print(f"basket.csv now has {len(basket) + len(added)} products ({len(added)} count from {start}).")


if __name__ == "__main__":
    main()
