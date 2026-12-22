# Лицензии и уведомления для внешних моделей

Все пути отсчитываются от `external/`. Тексты лицензий и уведомлений для EMF, UML2 и ECB перенесены из тех же ревизий, что и модели. Корневой `LICENSE` UseCase Forge остаётся на месте и относится к собственным материалам проекта.

## Спецификации OMG

| Ветка | Машиночитаемые документы | Опубликованные условия |
|---|---|---|
| `omg/uml/2.5.1/` | [UML, PrimitiveTypes, StandardProfile, UMLDI](https://www.omg.org/spec/UML/2.5.1/About-UML) | [UML 2.5.1, раздел LICENSES](https://www.omg.org/spec/UML/2.5.1/PDF) |
| `omg/dd/1.1/` | [DC, DG, DI](https://www.omg.org/spec/DD/1.1/About-DD) | [DD 1.1, раздел LICENSES](https://www.omg.org/spec/DD/1.1/PDF) |

Ссылки ведут к условиям соответствующих спецификаций OMG. Условия распространения каждой поставки проверяются отдельно.

## Что лежит рядом с моделями

| Материалы | Локальные файлы | Оригиналы в закреплённой ревизии |
|---|---|---|
| Eclipse EMF · `eclipse/emf/ecore/` | [eclipse/emf/LICENSE](eclipse/emf/LICENSE) и [eclipse/emf/NOTICE.md](eclipse/emf/NOTICE.md) | [EPL-2.0](https://github.com/eclipse-emf/org.eclipse.emf/blob/1db3bbcdba724232e507d05d8457f49a1dd8f773/LICENSE) · [Уведомления EMF](https://github.com/eclipse-emf/org.eclipse.emf/blob/1db3bbcdba724232e507d05d8457f49a1dd8f773/NOTICE.md) |
| Eclipse UML2 · `eclipse/uml2/model/`, `eclipse/uml2/metamodels/`, `eclipse/uml2/profiles/`, `eclipse/uml2/libraries/` | [eclipse/uml2/LICENSE](eclipse/uml2/LICENSE) и [eclipse/uml2/NOTICE.md](eclipse/uml2/NOTICE.md) | [EPL-2.0](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/LICENSE) · [Уведомления UML2 и перечень материалов OMG](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/NOTICE.md) |
| ECB · `dmpe/OOAD-UML/profiles/ECB.profile.xml` | [dmpe/OOAD-UML/LICENSE](dmpe/OOAD-UML/LICENSE) | [MIT, © 2016 John Malc](https://github.com/dmpe/OOAD-UML/blob/6f8e0f92a0c80add32e8f0373fba07fba523e9af/License) · [Исходный профиль](https://github.com/dmpe/OOAD-UML/blob/6f8e0f92a0c80add32e8f0373fba07fba523e9af/UB_7/ECB.profile.uml) |

Для ECB сохранены [отдельное уведомление об авторстве и условия MIT](dmpe/OOAD-UML/LICENSE). Papyrus указан в описании профиля как редактор.

При переносе материалов из EMF и UML2 сохраняйте относящиеся к ним документы обоих проектов, включая исходные уведомления. Официальные тексты — [EPL-2.0, разделы 3.2 и 3.3](https://www.eclipse.org/org/documents/epl-2.0/EPL-2.0.txt), [EPL-2.0 в HTML](https://www.eclipse.org/legal/epl-2.0/), [MIT](https://opensource.org/license/mit).

## Уведомления плагинов

| Копия в комплекте | Первоисточник |
|---|---|
| [eclipse/emf/notices/org.eclipse.emf.ecore/about.html](eclipse/emf/notices/org.eclipse.emf.ecore/about.html) | [Исходный about.html](https://github.com/eclipse-emf/org.eclipse.emf/blob/1db3bbcdba724232e507d05d8457f49a1dd8f773/plugins/org.eclipse.emf.ecore/about.html) |
| [eclipse/uml2/notices/org.eclipse.uml2.uml/about.html](eclipse/uml2/notices/org.eclipse.uml2.uml/about.html) | [Исходный about.html](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml/about.html) |
| [eclipse/uml2/notices/org.eclipse.uml2.types/about.html](eclipse/uml2/notices/org.eclipse.uml2.types/about.html) | [Исходный about.html](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.types/about.html) |
| [eclipse/uml2/notices/org.eclipse.uml2.uml.profile.standard/about.html](eclipse/uml2/notices/org.eclipse.uml2.uml.profile.standard/about.html) | [Исходный about.html](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.profile.standard/about.html) |
| [eclipse/uml2/notices/org.eclipse.uml2.uml.resources/about.html](eclipse/uml2/notices/org.eclipse.uml2.uml.resources/about.html) | [Исходный about.html](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/about.html) |

У четырёх плагинов UML2 в тексте `about.html` осталось упоминание [EPL-1.0](https://www.eclipse.org/legal/epl/epl-v10.html), а ссылка ведёт к версии 2.0. Файлы сохранены без редактирования. В выбранной ревизии корневые `LICENSE` и `NOTICE.md` объявляют EPL-2.0. Историю перехода можно сверить по коммитам [UML](https://github.com/eclipse-uml2/uml2/commit/da05a926e8c9323b8f33a127a7bb094431e855e4), [Types](https://github.com/eclipse-uml2/uml2/commit/2161fd2e79f0a4bae31dec4c1ab3ef3307b11987) и [ресурсов UML2](https://github.com/eclipse-uml2/uml2/commit/649d9dac6d8802187bb2cdc782c4e1f08a337d7e).

В уведомлении EMF есть условия для кода XML4J и Xerces, который входит в состав плагина. Перечисленные там Java-классы и JAR в этот набор XML не включены. В самом уведомлении сохранены исходные условия. Для справки — [архив Apache](https://www.apache.org/licenses/) и [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).

## Сторонние материалы OMG в Eclipse UML2

В [разделе Third-party Content](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/NOTICE.md#third-party-content) перечислены версии UML и MOF с указанием Object Management Group License. Сохраняем перечень в `eclipse/uml2/NOTICE.md`. Ниже даны ссылки на условия в разделах `LICENSES` самих спецификаций. Эти ссылки относятся к перечисленным материалам. Нормативные поставки OMG в `omg/` учтены отдельно.

| Позиция уведомления | Опубликованные источники |
|---|---|
| UML 2.4 | [Infrastructure](https://www.omg.org/spec/UML/2.4/Infrastructure/PDF#page=3) · [Superstructure](https://www.omg.org/spec/UML/2.4/Superstructure/PDF#page=3) |
| UML 2.4.1 | [Infrastructure](https://www.omg.org/spec/UML/2.4.1/Infrastructure/PDF#page=3) · [Superstructure](https://www.omg.org/spec/UML/2.4.1/Superstructure/PDF#page=2) |
| UML 2.5 | [Спецификация](https://www.omg.org/spec/UML/2.5/PDF#page=2) |
| MOF 2.4 | [Архив редакции 2.4 beta](https://www.omg.org/spec/MOF/2.4/Beta1/About-MOF) · [История версий](https://www.omg.org/spec/MOF/2.4.1/About-MOF) |
| MOF 2.4.1 | [Спецификация](https://www.omg.org/spec/MOF/2.4.1/PDF#page=2) |

Для позиции MOF 2.4 точный документ с условиями этой редакции подтвердить не удалось. Архив beta приведён только для поиска. Условия другой версии за неё не выдаются.

[Схема размещения](README.md) · [Реестр с источниками, ревизиями и SHA-256](sources.yaml)
