# Внешние модели UseCase Forge

Каталог определяется источником артефакта. Для стандартов OMG в путь включена версия спецификации. Для проектов из Git точная ревизия закреплена в [реестре источников](sources.yaml). В [сводке лицензий](LICENSES.md) собраны локальные копии и ссылки на условия поставщиков.

Например, [ECB](dmpe/OOAD-UML/README.md) взят из `dmpe/OOAD-UML`. Редактор Eclipse Papyrus и формат Eclipse UML2 записаны в метаданных профиля. Каталог `eclipse/papyrus/` понадобится, если появятся материалы самого проекта Papyrus.

## Материализация по карте

В редакции 3 [sources.yaml](sources.yaml) поле `id` задаёт стабильный ключ, `download` указывает HTTPS-адрес файла, `requires` содержит прямые зависимости с редакциями и числом ссылочных позиций. `companions` добавляет документы соответствующего проекта. Адреса `resources` и `aliases` служат для проверки зависимостей внутри XML. Внешние адреса из текста модели не запрашиваются.

Для полного набора нужны пять корней из `roots`. Один корень `ecb` приводит к 11 XML. Частичную выборку можно использовать для анализа. Для общей сборки проверьте весь комплект командой `python3 utils/sync_external/sync_external.py verify` из корня проекта.

## Комплекты для импорта

Пути в таблице отсчитываются от `external/`. Одна строка соответствует одному запуску импортёра и одному манифесту.

| Каталог | Состав | Назначение |
|---|---|---|
| `omg/uml/2.5.1/metamodel/` | UML, PrimitiveTypes, StandardProfile, UMLDI | Нормативная модель UML и обмен диаграммами |
| `omg/dd/1.1/metamodel/` | DC, DG, DI | Определения для диаграмм, используемые при обработке UMLDI |
| `eclipse/emf/ecore/` | Ecore | Базовые конструкции метамоделирования для M2 |
| `eclipse/uml2/model/` | UML, Types | Метаклассы и типы Eclipse UML2 |
| `eclipse/uml2/model/standard/` | Standard | Стандартные стереотипы в Ecore |
| `eclipse/uml2/metamodels/` | UML, Ecore | Цели ссылок `pathmap://UML_METAMODELS/…` |
| `eclipse/uml2/profiles/` | Ecore, Standard, UML2 | Первые два применяются в UML.metamodel.uml. Последний нужен для исследования |
| `eclipse/uml2/libraries/` | UMLPrimitiveTypes, EcorePrimitiveTypes | Библиотеки примитивов |
| `dmpe/OOAD-UML/profiles/` | ECB-Profile 0.1.0 | Роли Boundary, Control и Entity для Robustness Diagram |

## Пути на этапах обработки

| Корень в репозитории | Содержимое |
|---|---|
| `external/` | Исходные XML и документация поставщиков. Правила разрешения ссылок хранятся отдельно от исходных байтов |
| `import/` | Зеркало каталогов с XML. Каждый комплект содержит YAML и `.import-manifest.json` |
| `test/import/` | Эталонные YAML для сравнения. Обновляются отдельно от обычного импорта |
| `resolved/` | Граф ссылок UML и DD публикуется в `omg/uml/2.5.1/metamodel/references.yaml` относительно этого корня |
| `inventory/` | Инвентаризация того же графа в `omg/uml/2.5.1/metamodel/` |
| `utils/` | Импортёр, резолвер с конфигурацией `resolve_uml_metamodel_references/uml-2.5.1.yaml` и инвентаризация |
| `openspec/` | Действующие спецификации, предложения и архив принятых изменений |

Для собственных элементов M1 и M2 Forge использует внешние декларации как источники. Проектные расширения следует описывать отдельно от исходников поставщиков. Комплект ECB обслуживает Robustness Diagram. Использование UML для диаграмм вариантов использования, классов, последовательностей и компонентов само по себе не требует подключения ECB.

## Импорт

Для прототипа M2 достаточно начать с `eclipse/emf/ecore` и `eclipse/uml2/model`. Для повторной обработки всех 19 XML из корня проекта в окружении с зависимостями импортёра выполните

```sh
for source_dir in omg/uml/2.5.1/metamodel omg/dd/1.1/metamodel \
  eclipse/emf/ecore eclipse/uml2/model eclipse/uml2/model/standard \
  eclipse/uml2/metamodels eclipse/uml2/profiles eclipse/uml2/libraries \
  dmpe/OOAD-UML/profiles
do
  python3 utils/import_uml_metamodel/import_uml_metamodel.py --input-dir "external/$source_dir" || exit 1
done
```

Импортёр читает XML только на верхнем уровне выбранного каталога. Для ECB он создаёт `import/dmpe/OOAD-UML/profiles/ECB.profile.yaml`. Граф `uml-dd-v1` охватывает семь документов OMG. Привязка стереотипов ECB к графу описана в проекте OpenSpec `support-eclipse-uml2-profiles`. Файл `resolved/dmpe/OOAD-UML/profiles/profiles.yaml` появится после реализации этого изменения.

## Разрешение ссылок и проверка

Записи `files` и значения `resources` в [sources.yaml](sources.yaml) отсчитываются от `external/`. Контрольные суммы относятся к сохранённым байтам. Для OMG указаны адреса публикаций и исходные имена XMI. Правила сопоставления версий OMG и исключения остаются в конфигурации резолвера UML/DD.

Для Eclipse запись `resources` связывает URI с локальным файлом. Псевдоним в `aliases` сопоставляет Types 4.0.0 с 5.0.0 для шести ссылок из `UML2.profile.uml` согласно [регистрации TypesPackage](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.types/plugin.xml). Относительные ссылки разрешаются по `originalName` в каталоге документа. Так 34 ссылки из `UML.metamodel.uml` ведут к `eclipse/uml2/metamodels/Ecore.metamodel.uml.xml`. Пространство имён пакета Ecore задаёт корневой EPackage.

При переносе на 22 декабря 2026 года для Eclipse и ECB отдельно проверены цели 799 внешних `href`, 4 позиций `xsi:schemaLocation` и 2 684 позиций `eType`, `eClassifier` и `eSuperTypes`. Реестр служит для сверки. Импортёр использует XML и собственные манифесты. Проверка ссылок не включает исполнение OCL и поведение UML.

## Исходные документы

| Файл в проекте | Источник |
|---|---|
| [omg/uml/2.5.1/metamodel/ptc-18-01-01.xml](omg/uml/2.5.1/metamodel/ptc-18-01-01.xml) | [UML.xmi](https://www.omg.org/spec/UML/20161101/UML.xmi) |
| [omg/uml/2.5.1/metamodel/ptc-18-01-02.xml](omg/uml/2.5.1/metamodel/ptc-18-01-02.xml) | [PrimitiveTypes.xmi](https://www.omg.org/spec/UML/20161101/PrimitiveTypes.xmi) |
| [omg/uml/2.5.1/metamodel/ptc-18-01-03.xml](omg/uml/2.5.1/metamodel/ptc-18-01-03.xml) | [StandardProfile.xmi](https://www.omg.org/spec/UML/20161101/StandardProfile.xmi) |
| [omg/uml/2.5.1/metamodel/ptc-18-01-04.xml](omg/uml/2.5.1/metamodel/ptc-18-01-04.xml) | [UMLDI.xmi](https://www.omg.org/spec/UML/20161101/UMLDI.xmi) |
| [omg/dd/1.1/metamodel/DC.xml](omg/dd/1.1/metamodel/DC.xml) | [DC.xmi](https://www.omg.org/spec/DD/20131001/DC.xmi) |
| [omg/dd/1.1/metamodel/DG.xml](omg/dd/1.1/metamodel/DG.xml) | [DG.xmi](https://www.omg.org/spec/DD/20131001/DG.xmi) |
| [omg/dd/1.1/metamodel/DI.xml](omg/dd/1.1/metamodel/DI.xml) | [DI.xmi](https://www.omg.org/spec/DD/20131001/DI.xmi) |
| [eclipse/emf/ecore/Ecore.ecore.xml](eclipse/emf/ecore/Ecore.ecore.xml) | [Ecore.ecore](https://github.com/eclipse-emf/org.eclipse.emf/blob/1db3bbcdba724232e507d05d8457f49a1dd8f773/plugins/org.eclipse.emf.ecore/model/Ecore.ecore) |
| [dmpe/OOAD-UML/profiles/ECB.profile.xml](dmpe/OOAD-UML/profiles/ECB.profile.xml) | [ECB.profile.uml](https://github.com/dmpe/OOAD-UML/blob/6f8e0f92a0c80add32e8f0373fba07fba523e9af/UB_7/ECB.profile.uml) |
| [eclipse/uml2/libraries/EcorePrimitiveTypes.library.uml.xml](eclipse/uml2/libraries/EcorePrimitiveTypes.library.uml.xml) | [EcorePrimitiveTypes.library.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/libraries/EcorePrimitiveTypes.library.uml) |
| [eclipse/uml2/libraries/UMLPrimitiveTypes.library.uml.xml](eclipse/uml2/libraries/UMLPrimitiveTypes.library.uml.xml) | [UMLPrimitiveTypes.library.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/libraries/UMLPrimitiveTypes.library.uml) |
| [eclipse/uml2/metamodels/Ecore.metamodel.uml.xml](eclipse/uml2/metamodels/Ecore.metamodel.uml.xml) | [Ecore.metamodel.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/metamodels/Ecore.metamodel.uml) |
| [eclipse/uml2/metamodels/UML.metamodel.uml.xml](eclipse/uml2/metamodels/UML.metamodel.uml.xml) | [UML.metamodel.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/metamodels/UML.metamodel.uml) |
| [eclipse/uml2/model/Types.ecore.xml](eclipse/uml2/model/Types.ecore.xml) | [Types.ecore](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.types/model/Types.ecore) |
| [eclipse/uml2/model/UML.ecore.xml](eclipse/uml2/model/UML.ecore.xml) | [UML.ecore](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml/model/UML.ecore) |
| [eclipse/uml2/model/standard/Standard.ecore.xml](eclipse/uml2/model/standard/Standard.ecore.xml) | [Standard.ecore](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.profile.standard/model/Standard.ecore) |
| [eclipse/uml2/profiles/Ecore.profile.uml.xml](eclipse/uml2/profiles/Ecore.profile.uml.xml) | [Ecore.profile.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/Ecore.profile.uml) |
| [eclipse/uml2/profiles/Standard.profile.uml.xml](eclipse/uml2/profiles/Standard.profile.uml.xml) | [Standard.profile.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/Standard.profile.uml) |
| [eclipse/uml2/profiles/UML2.profile.uml.xml](eclipse/uml2/profiles/UML2.profile.uml.xml) | [UML2.profile.uml](https://github.com/eclipse-uml2/uml2/blob/94fcae32ce92207a4930b75dbc847b2c88d5d775/plugins/org.eclipse.uml2.uml.resources/profiles/UML2.profile.uml) |
