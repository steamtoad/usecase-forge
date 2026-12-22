# ECB-Profile 0.1.0 · роли Robustness

[ECB.profile.xml](profiles/ECB.profile.xml) — учебный UML-профиль из [dmpe/OOAD-UML](https://github.com/dmpe/OOAD-UML/blob/6f8e0f92a0c80add32e8f0373fba07fba523e9af/UB_7/ECB.profile.uml). Автор использовал Eclipse Papyrus. В репозитории UseCase Forge профиль служит внешним источником для проектирования ролей Robustness. Версия 0.1.0 и дата 2016-04-08 взяты из аннотации PapyrusVersion.

| Стереотип | Расширение | Базовая метасущность |
|---|---|---|
| `Boundary` | `Class_Boundary` | `UML::Class` |
| `Control` | `Class_Control` | `UML::Class` |
| `Entity` | `Class_Entity` | `UML::Class` |

Каждому стереотипу соответствует свойство `base_Class`. При анализе M2 различайте `ECB-Profile::Entity` и `StandardProfile::Entity` из поставки OMG UML 2.5.1. У второго базой служит `Component`. Три блока Ecore внутри `eAnnotations` содержат сохранённые определения профиля. При подсчёте стереотипов используйте непосредственные `packagedElement` с типом `uml:Stereotype`.

Профиль описывает роли. Правила взаимодействия участников, привязка к шагам сценария и оформление диаграммы в нём отсутствуют. Отдельный пример XML-объявления типа диаграммы доступен в [WhiteStarUML](https://github.com/StevenTCramer/WhiteStarUml/blob/ce81391423f46d8ef45331cc9243150101bddf37/staruml-standard/deploy/staruml-standard/profiles/umlstandard/UMLStandard.prf#L914-L926). В этом инструменте `RobustnessDiagram` основана на `ClassDiagram` и использует палитры `Analysis` и `Class`.

## Происхождение и проверка

Исходный коммит — [6f8e0f92a0c80add32e8f0373fba07fba523e9af](https://github.com/dmpe/OOAD-UML/commit/6f8e0f92a0c80add32e8f0373fba07fba523e9af). [Лицензия источника](https://github.com/dmpe/OOAD-UML/blob/6f8e0f92a0c80add32e8f0373fba07fba523e9af/License) — MIT, © 2016 John Malc. Копия находится в [LICENSE](LICENSE).

| Исходный путь | Локальное имя | SHA-256 исходных байтов |
|---|---|---|
| `UB_7/ECB.profile.uml` | `profiles/ECB.profile.xml` | `d70af5a0029d77ef6796766c3079c93848f914bc1f7c014cb5764a275ce0cf69` |
| `License` | `LICENSE` | `d9510f7b34ade5435cc13a059c49854887e587e645d05078c33a9918c3a475fb` |

У обоих файлов сохранены исходные байты. Расширение `.xml` позволяет штатному импортёру обнаружить XMI. При открытии в Papyrus можно дать копии исходное имя `ECB.profile.uml`.

## Совместимость с UseCase Forge

На коммите `54c9845` структурный импорт XML в YAML проходит без предупреждений. Для отдельной проверки из корня проекта в окружении с зависимостями импортёра выполните

```sh
python3 utils/import_uml_metamodel/import_uml_metamodel.py --input-dir external/dmpe/OOAD-UML/profiles
```

Индексатор `uml-dd-v1` отклоняет этот документ с `UNSUPPORTED_DOCUMENT` на пути `/1`. При последующем подключении профиля к графу потребуется учесть следующие особенности.

- Корень документа — `uml:Profile` из пространства `http://www.eclipse.org/uml2/5.0.0/UML`. В действующем профиле резолвера корнем служит `xmi:XMI` с вложенным пакетом или профилем OMG.
- Ссылки UML на метакласс используют `pathmap://UML_METAMODELS/UML.metamodel.uml#Class`. Ссылки Ecore используют `http://www.eclipse.org/uml2/5.0.0/UML#//Class`.
- В модели Eclipse основная цель — `UML.ecore#//Class`. Для сопоставления с `UML::StructuredClassifiers::Class` в поставке OMG нужно явное правило. Сведения о происхождении и аннотации Ecore следует сохранять отдельно от семантики трёх расширений.

Файл хранится за пределами штатных каталогов UML 2.5.1 и DD 1.1. В ранее принятый снимок графа и инвентаризации он не входит.


[Схема размещения](../../README.md) · [Лицензии](../../LICENSES.md)
