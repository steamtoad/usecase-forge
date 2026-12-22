# Карта файлов и источников

Снимок карты версии 3. Полный состав — 19 XML в девяти комплектах и 10 документов поставщиков. Для обхода всех XML достаточно пяти корней. В скобках после зависимости указано число ссылочных позиций.

| Корень в команде `--root` | XML с учётом зависимостей | Лицензии и уведомления | Все файлы поставщиков |
|---|---:|---:|---:|
| `omg.standard` | 3 | 0 | 3 |
| `omg.umldi` | 5 | 0 | 5 |
| `omg.dg` | 3 | 0 | 3 |
| `ecb` | 11 | 10 | 21 |
| `profile.uml2` | 11 | 9 | 20 |

Каждый файл обрабатывается один раз, даже если на него указывают несколько ссылок. Шесть ресурсов образуют один цикл взаимных зависимостей — две метамодели, профили Ecore и Standard, две библиотеки примитивов. Сначала собирается полный набор ресурсов, затем проверяются фактические цели.

## Прямые зависимости XML

Здесь 41 направленное ребро и 3 890 внешних ссылочных позиций. Для профиля ECB нужны две прямые цели. С учётом транзитивных зависимостей получается 11 XML, включая исходный профиль. Самостоятельный профиль расширений UML2 загружается пятым корнем.

| ID ресурса | Файл в external/ | Прямые цели | Закреплённый источник |
|---|---|---|---|
| `omg.uml` | `omg/uml/2.5.1/metamodel/ptc-18-01-01.xml` | `omg.primitives` (200) | [UML.xmi](https://www.omg.org/spec/UML/20161101/UML.xmi) |
| `omg.primitives` | `omg/uml/2.5.1/metamodel/ptc-18-01-02.xml` | — | [PrimitiveTypes.xmi](https://www.omg.org/spec/UML/20161101/PrimitiveTypes.xmi) |
| `omg.standard` | `omg/uml/2.5.1/metamodel/ptc-18-01-03.xml` | `omg.uml` (35) | [StandardProfile.xmi](https://www.omg.org/spec/UML/20161101/StandardProfile.xmi) |
| `omg.umldi` | `omg/uml/2.5.1/metamodel/ptc-18-01-04.xml` | `omg.di` (22), `omg.uml` (16), `omg.primitives` (29) | [UMLDI.xmi](https://www.omg.org/spec/UML/20161101/UMLDI.xmi) |
| `omg.dc` | `omg/dd/1.1/metamodel/DC.xml` | `omg.primitives` (12) | [DC.xmi](https://www.omg.org/spec/DD/20131001/DC.xmi) |
| `omg.dg` | `omg/dd/1.1/metamodel/DG.xml` | `omg.dc` (30), `omg.primitives` (49) | [DG.xmi](https://www.omg.org/spec/DD/20131001/DG.xmi) |
| `omg.di` | `omg/dd/1.1/metamodel/DI.xml` | `omg.dc` (3), `omg.uml` (2), `omg.primitives` (5) | [DI.xmi](https://www.omg.org/spec/DD/20131001/DI.xmi) |
| `emf.ecore` | `eclipse/emf/ecore/Ecore.ecore.xml` | — | [Ecore.ecore](https://raw.githubusercontent.com/eclipse-emf/org.eclipse.emf/1db3bbcdba724232e507d05d8457f49a1dd8f773/plugins/org.eclipse.emf.ecore/model/Ecore.ecore) |
| `ecb` | `dmpe/OOAD-UML/profiles/ECB.profile.xml` | `meta.uml` (4), `uml2.uml` (6) | [ECB.profile.uml](https://raw.githubusercontent.com/dmpe/OOAD-UML/6f8e0f92a0c80add32e8f0373fba07fba523e9af/UB_7/ECB.profile.uml) |
| `lib.ecore` | `eclipse/uml2/libraries/EcorePrimitiveTypes.library.uml.xml` | `uml2.standard` (1), `profile.standard` (1) | [EcorePrimitiveTypes.library.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/libraries/EcorePrimitiveTypes.library.uml) |
| `lib.uml` | `eclipse/uml2/libraries/UMLPrimitiveTypes.library.uml.xml` | `uml2.standard` (1), `profile.ecore` (3), `profile.standard` (1) | [UMLPrimitiveTypes.library.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/libraries/UMLPrimitiveTypes.library.uml) |
| `meta.ecore` | `eclipse/uml2/metamodels/Ecore.metamodel.uml.xml` | `uml2.standard` (1), `profile.ecore` (3), `profile.standard` (1) | [Ecore.metamodel.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/metamodels/Ecore.metamodel.uml) |
| `meta.uml` | `eclipse/uml2/metamodels/UML.metamodel.uml.xml` | `lib.uml` (331), `meta.ecore` (34), `uml2.standard` (1), `profile.ecore` (3), `profile.standard` (1) | [UML.metamodel.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/metamodels/UML.metamodel.uml) |
| `uml2.types` | `eclipse/uml2/model/Types.ecore.xml` | — | [Types.ecore](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.types/model/Types.ecore) |
| `uml2.uml` | `eclipse/uml2/model/UML.ecore.xml` | `emf.ecore` (2269), `uml2.types` (330) | [UML.ecore](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml/model/UML.ecore) |
| `uml2.standard` | `eclipse/uml2/model/standard/Standard.ecore.xml` | `emf.ecore` (50), `uml2.uml` (35) | [Standard.ecore](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.profile.standard/model/Standard.ecore) |
| `profile.ecore` | `eclipse/uml2/profiles/Ecore.profile.uml.xml` | `emf.ecore` (131), `lib.ecore` (28), `meta.uml` (22), `uml2.uml` (84) | [Ecore.profile.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/Ecore.profile.uml) |
| `profile.standard` | `eclipse/uml2/profiles/Standard.profile.uml.xml` | `meta.uml` (36), `profile.ecore` (3) | [Standard.profile.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/Standard.profile.uml) |
| `profile.uml2` | `eclipse/uml2/profiles/UML2.profile.uml.xml` | `emf.ecore` (12), `lib.uml` (7), `meta.uml` (25), `uml2.types` (6), `uml2.uml` (57) | [UML2.profile.uml](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/UML2.profile.uml) |

## Сопроводительные файлы

Каждому ресурсу проекта сопоставляется комплект `companions` из его записи в `projects`. Для документов OMG в реестре записаны ссылки на условия соответствующих спецификаций [UML 2.5.1](https://www.omg.org/spec/UML/2.5.1/PDF) и [DD 1.1](https://www.omg.org/spec/DD/1.1/PDF).

| ID ресурса | Путь и источник |
|---|---|
| `emf.license` | [eclipse/emf/LICENSE](https://raw.githubusercontent.com/eclipse-emf/org.eclipse.emf/1db3bbcdba724232e507d05d8457f49a1dd8f773/LICENSE) |
| `emf.notice` | [eclipse/emf/NOTICE.md](https://raw.githubusercontent.com/eclipse-emf/org.eclipse.emf/1db3bbcdba724232e507d05d8457f49a1dd8f773/NOTICE.md) |
| `emf.about` | [eclipse/emf/notices/org.eclipse.emf.ecore/about.html](https://raw.githubusercontent.com/eclipse-emf/org.eclipse.emf/1db3bbcdba724232e507d05d8457f49a1dd8f773/plugins/org.eclipse.emf.ecore/about.html) |
| `ecb.license` | [dmpe/OOAD-UML/LICENSE](https://raw.githubusercontent.com/dmpe/OOAD-UML/6f8e0f92a0c80add32e8f0373fba07fba523e9af/License) |
| `uml2.license` | [eclipse/uml2/LICENSE](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/LICENSE) |
| `uml2.notice` | [eclipse/uml2/NOTICE.md](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/NOTICE.md) |
| `uml2.types.about` | [eclipse/uml2/notices/org.eclipse.uml2.types/about.html](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.types/about.html) |
| `uml2.standard.about` | [eclipse/uml2/notices/org.eclipse.uml2.uml.profile.standard/about.html](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.profile.standard/about.html) |
| `uml2.resources.about` | [eclipse/uml2/notices/org.eclipse.uml2.uml.resources/about.html](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/about.html) |
| `uml2.uml.about` | [eclipse/uml2/notices/org.eclipse.uml2.uml/about.html](https://raw.githubusercontent.com/eclipse-uml2/uml2/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml/about.html) |

## Источники и редакции

| Проект | Версия или коммит |
|---|---|
| [omg/uml](https://www.omg.org/spec/UML/2.5.1/About-UML) | `2.5.1` |
| [omg/dd](https://www.omg.org/spec/DD/1.1/About-DD) | `1.1` |
| [eclipse/emf](https://github.com/eclipse-emf/org.eclipse.emf/tree/1db3bbcdba724232e507d05d8457f49a1dd8f773) | `1db3bbcdba724232e507d05d8457f49a1dd8f773` |
| [eclipse/uml2](https://github.com/eclipse-uml2/uml2/tree/94fcae32ce92207a4930b75dbc847b2c88d5d775) | `94fcae32ce92207a4930b75dbc847b2c88d5d775` |
| [dmpe/OOAD-UML](https://github.com/dmpe/OOAD-UML/tree/6f8e0f92a0c80add32e8f0373fba07fba523e9af) | `6f8e0f92a0c80add32e8f0373fba07fba523e9af` |

Оригинальные URI, псевдонимы, адреса для просмотра и загрузки, размеры и SHA-256 приведены в [sources.yaml](../../external/sources.yaml). [Порядок запуска](README.md) описывает обновление по согласованной карте.
