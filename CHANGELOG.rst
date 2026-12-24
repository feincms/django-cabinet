Change log
==========

Next version
~~~~~~~~~~~~

0.27.2 (2026-12-24)
~~~~~~~~~~~~~~~~~~~

- Tweaked the position and size of the favorite stars.

0.27.1 (2026-12-23)
~~~~~~~~~~~~~~~~~~~

- Made the favorite stars larger and drew them as SVG icons; the star
  characters were tiny with some fonts.

0.27 (2026-12-23)
~~~~~~~~~~~~~~~~~

- **Security:** The views of the file admin look up files through the
  admin's ``get_queryset()`` and folders through the queryset of the
  registered folder admin, if there is one; before, files and folders hidden
  by a custom ``get_queryset()`` could be moved, changed, deleted, viewed or
  used as upload target by their pk. The new
  ``FileAdminBase.get_folder_queryset(request)`` returns the folders which
  may be used, all folders if no folder admin is registered.
- **Security:** The folder tree, the subfolders in the file list, the parent
  folder of the folder form, the folder of the file form and the "Move files
  to folder" form only list the folders of ``get_folder_queryset()``, and the
  number of files and subfolders shown for each folder only counts those of
  the admin querysets. Before, they showed the names of all folders and
  counted files hidden by a custom ``get_queryset()``.
  ``get_folder_tree_queryset()`` returns ``get_folder_queryset()`` by default,
  ``folders_annotate_counts()`` takes ``request``.
- Documented how to serve uploaded files safely; django-cabinet accepts files
  of any type, including HTML and SVG files with JavaScript.
- Offered the "Move files to folder" action only to users with the
  permission to change files. Moving files always required it, but users
  who were only allowed to view files saw the action and got a "permission
  denied" error.
- Added the star for adding or removing favorites to the folders in the file
  list too, not only next to the title of the current folder.
- Dropped support for Django 3.2; current versions of django-tree-queries do
  not work with it anymore.

0.26 (2026-12-14)
~~~~~~~~~~~~~~~~~

- Added favorite folders above the folder tree next to the file list. The
  star next to the folder title adds or removes the current folder. Favorites
  are stored in a cookie per browser and user and are drop targets for moving
  files like the folders in the tree.

0.25 (2026-12-05)
~~~~~~~~~~~~~~~~~

- The raw ID widget shows the admin preview of the image (django-imagefield's
  ``preview`` format, 300x300 by default) instead of the original. File models
  without a django-imagefield field show the original image or nothing.
  Requires django-imagefield 0.26.

0.24.2 (2026-12-05)
~~~~~~~~~~~~~~~~~~~

- Loaded the image preview of the raw ID widget lazily. Forms referencing
  many large images loaded all of them at full size.

0.24.1 (2026-11-30)
~~~~~~~~~~~~~~~~~~~

- Fixed the breadcrumbs on Django 6.1, which renders them as an ordered list.

0.24 (2026-11-26)
~~~~~~~~~~~~~~~~~

- Used Django admin's CSS variables for colors and border radii, so that the
  file list, its icons and the upload overlay follow dark mode and admin
  themes.

0.23 (2026-11-08)
~~~~~~~~~~~~~~~~~

0.22 (2026-10-29)
~~~~~~~~~~~~~~~~~

- Added a link to the root folder to the folder tree and showed all root
  folders, starting with the one containing the current folder. The tree is
  also shown in the root folder now.
- Loaded subfolders in the folder tree only when expanding a folder, either
  by clicking or by hovering over it while dragging files.

0.21 (2026-10-28)
~~~~~~~~~~~~~~~~~

- Added a collapsible folder tree next to the file list. By default it shows
  the subtree of the current root folder; override
  ``FileAdminBase.get_folder_tree_queryset`` to change this.
- Allowed moving files by dragging them onto folders in the tree or in the
  file list. Dragging a selected file moves all selected files. Collapsed
  folders in the tree expand when hovering over them while dragging.
- Ordered folders in the move files to folder tree by name.

0.20.1 (2026-10-17)
~~~~~~~~~~~~~~~~~~~

- EXPERIMENTAL: Added the file's primary key (``id``) to the additional data
  in the CKEditor 4 filebrowser callback protocol. django-prose-editor needs it
  to reference files, since the URL alone doesn't identify them reliably.

0.20 (2026-10-16)
~~~~~~~~~~~~~~~~~

- Added Django 6.1.
- Allowed searching files by ID.
- Allowed sorting files by name, creation and modification date. The dates
  are shown in their own columns now.
- Added permission checks to the upload and the move files to folder views.
- Folder views check folder permissions instead of file permissions.
- Root folder names are only required to be unique among root folders.
- Fixed crashes caused by invalid query parameters in several admin views.
- Fixed the folder listing showing files of subfolders when the search term
  is empty.
- Escaped and truncated the list of protected objects when deleting a folder
  fails.
- Fixed a crash of the raw ID widget when the file model isn't registered with
  the admin site.
- Fixed archive names of duplicate files with multiple dots.
- Failed drag and drop uploads do not stall the upload progress anymore.
- Images are closed after checking uploads.
- The name returned by the storage is used when overwriting files.
- Removed a workaround for Django 1.11.


0.19 (2026-06-09)
~~~~~~~~~~~~~~~~~

- Fixed a bug where passing ``folder__id__exact`` twice in the URL would
  mistakenly use the first instead of the second value. Also, tightened folder
  ID validation a bit.
- Improved the folder selection when moving files a bit: The hierarchy is now
  collapsed except for the path to the current folder.
- EXPERIMENTAL: Added additional data (caption, alt text etc.) to the CKEditor
  4 filebrowser callback protocol. CKEditor 4 doesn't do anything with it, but
  `django-prose-editor <https://django-prose-editor.readthedocs.io/>`__ will.
- Added Python 3.14, Django 6.0.


0.18 (2025-08-28)
~~~~~~~~~~~~~~~~~

- Updated pre-commit hooks.
- Added Python 3.13, Django 5.2.
- Improved the folder deletion error messages (differentiate between missing
  permissions and protection errors).
- Clarified the "delete folder" checkbox a bit: Folders containing files will
  not be deleted.


0.17 (2024-09-24)
~~~~~~~~~~~~~~~~~

- Pruned the CI matrix.
- Dropped compatibility with Python < 3.10.
- Added russian translations. Thanks @1vank1n.


0.16 (2024-07-30)
~~~~~~~~~~~~~~~~~

- Dropped support for Python 3.8.
- Added a management command which allows exporting a folder as a ZIP archive.
  Thanks @fabiangermann!


0.15 (2024-07-01)
~~~~~~~~~~~~~~~~~

- Added a Turkish translation. Thanks @mcihad!
- Added the ``extra_context`` argument to our ``changelist_view``. Thanks
  @underdoeg!
- Switched from ESLint to biome.
- Dropped the inline upload form in the cabinet foreign key widget. It was
  extremely slow when having many folders and many cabinet foreign keys.


0.14 (2024-02-02)
~~~~~~~~~~~~~~~~~

- Added Django 5.0, Python 3.12.
- Updated the pre-commit hooks and added ESLint again (it was inadvertently
  dropped).
- Dropped the unique constraint on folder name per subfolder. Duplicate names
  are a minor issue compared to the integrity errors which happen while loading
  fixtures.


0.13 (2023-07-21)
~~~~~~~~~~~~~~~~~

- Added Django 4.1 and 4.2 to the CI matrix.
- Added Python 3.11.
- Switched to ruff and hatchling.
- Documented that you should add a ``post_delete`` handler yourself when
  replacing the default file model.
- Fixed a problem where the folder filter stopped working in the upcoming
  Django 5.0.


`0.12`_ (2022-09-19)
~~~~~~~~~~~~~~~~~~~~

.. _0.12: https://github.com/matthiask/django-cabinet/compare/0.11...0.12

- Fixed a bug where mixins couldn't be used as base classes of a custom
  file model.
- Changed the file admin to never collapse the advanced fieldset by
  default.
- Switched from Travis CI to GitHub actions.
- Fixed a regression where the CKEditor plugin's ``forms.Media`` declaration
  was missing the jQuery dependency.
- Specified the default ``AutoField`` for django-cabinet to avoid migrations.
- Added an additional safeguard against unhandleable images.
- Fixed the ``default_app_config`` deprecation warning.
- Raised the minimum versions of Python to 3.8 and Django to 3.2.


`0.11`_ (2020-09-12)
~~~~~~~~~~~~~~~~~~~~

- Verified compatibility with Django 3.1 and Python 3.8 (no changes
  necessary).
- Removed ``skipIf`` statements from the testsuite still referencing
  Django < 1.11.
- Switched the testsuite to using sqlite3 instead of PostgreSQL.
  django-tree-queries supports different databases
- Dropped Python 3.4 from the testsuite.
- Updated ESLint and prettier used to format and check the
  CSS/JavaScript code.
- Added isort.


`0.10`_ (2019-12-19)
~~~~~~~~~~~~~~~~~~~~

- Changed files and folders to reuse more of django-tree-queries.
- Made our inline upload JavaScript specify its dependency on
  ``django.jQuery``.
- Verified compatibility with Django 3.0.
- Changed the abstract file model to protect files against cascading
  folder deletions.


`0.9`_ (2019-04-15)
~~~~~~~~~~~~~~~~~~~

- Changed ``CabinetForeignKey`` to reference the configured file model
  by default.
- Limited the maximum width of the inline folder select widget.
- Added tests for the ``CabinetForeignKey``.
- Hardened the file upload route a bit.
- Removed a leftover call to versatileimagefields'
  ``delete_all_created_images`` function.
- Improved test coverage, mainly by actually writing more tests.
- Changed ``reverse`` call sites to explicitly specify ``current_app``.
- Implemented optional autoselection of the last visited folder by
  explicitly specifying ``?folder__id__exact=last``.
- Made ``CabinetForeignKey`` automatically open the last folder for new
  files.
- Dropped compatibility with Django 1.8 again.
- Made our JS files' dependency on ``django.jQuery`` explicit.
- Raised the length of file fields from ``100`` to ``1000``.


`0.8`_ (2018-12-14)
~~~~~~~~~~~~~~~~~~~

- Fix a problem where newer Django versions would crash because of a
  missing ``inline_admin_formsets`` variable in the admin change form
  context.
- Fixed the folder hierarchy loop detection to not enter an infinite
  loop itself.
- Fixed the breadcrumbs parent folder links.
- Also prevented root folders with same name.
- Added django-tree-queries_ for helping manage the folder tree.
- Made search only search the current folder and its descendants.
- Changed ``OverwriteMixin`` to only overwrite files once as intended.
- Fixed a crash when moving several files at once with newer Django
  versions.
- Reinstated the PPOI functionality in the default file admin interface.
- Added a ``cabinet.fields.CabinetForeignKey`` drop-in replacement which
  extends the ``raw_id_fields`` administration interface with a direct
  upload facility.
- Added configuration to make running prettier and ESLint easy.
- Added compatibility with Django 1.8 so that migrating files from
  prehistoric django-filer versions gets easier.
- Added more visible UI to upload several files at once.
- Added timestamps to folders and files.
- Added support for using django-cabinet as a CKEditor filebrowser.
- Changed ``FileAdmin.get_fieldsets`` to automatically generate fitting
  fieldsets using the file mixins' verbose name and editable fields.
- Added a filter for only showing files of a certain type.
- Improved test coverage a bit and updated the documentation after
  actually using a swappable file model in a project.
- Fixed a crash when an invalid primary key was specified as a query
  parameter in the admin changelist.
- Modified responses when adding or editing files to always redirect to
  the containing folder instead of the root folder.
- Fixed a possible crash when setting ``_overwrite`` to true but
  uploading no new file.


`0.7`_ (2018-03-28)
~~~~~~~~~~~~~~~~~~~

- Switched the image field from django-versatileimagefield_ to
  django-imagefield_. The latter uses the same database layout
  as the former, but there are differences when it comes to image
  generation and generating thumbnail URLs.


`0.6`_ (2018-03-18)
~~~~~~~~~~~~~~~~~~~

- Changed ``admin_details`` to not include superfluous ``<br>`` tags.
- Changed the ``accept_file`` methods on file mixins to return bools and
  not raise exceptions.
- Fixed the ``OverwriteMixin`` to call ``delete_files`` so that e.g.
  the ``imagefield`` gets a chance of removing stale
  thumbnails.
- Dropped the useless ``AbstractFile``, and renamed ``AbstractFileBase``
  to ``AbstractFile``.
- Added a guide on how to swap out the file model.
- Added a hint to the files changelist that drag-drop upload is
  possible.
- Disabled the drag-drop upload on the root folder (which would not have
  worked anyway, because files cannot be added to the root folder).
- Added ``unify`` so that only one quoting style is used in the code.
- Changed the order of ``accept_file`` methods called to the order of
  ``FILE_FIELDS`` instead of the MRO (resp. the classes where the file
  fields are defined initially).
- Fixed the double saves in ``OverwriteMixin``, and hopefully avoided
  edge case-y problems with ``delete_files``.


`0.5`_ (2018-03-13)
~~~~~~~~~~~~~~~~~~~

- Made the folder CRUD functionality preserve query parameters so that
  ``raw_id_fields`` popups work seamlessly.
- Fixed the changelist to not crash when images are broken.
- Changed the admin fieldsets to only show fields related to one file
  type when a cabinet file is filled in already.
- Fixed a bug where adding subfolders would succeed, but redirect to the
  root folder.
- Added an admin action for moving multiple files at once to a different
  folder.


`0.4`_ (2017-07-04)
~~~~~~~~~~~~~~~~~~~

- Made file model mixins determine themselves whether they can accept an
  upload or not.
- Refactoring and code cleanups.
- Tweaked the file list a bit.


`0.3`_ (2017-06-21)
~~~~~~~~~~~~~~~~~~~

- Added upload progress (only files, not bytes).
- Implemented cleaning of storage when deleting and replacing files.


`0.2`_ (2017-06-21)
~~~~~~~~~~~~~~~~~~~

- Allow replacing files remotely.
- Added caption, copyright and alt text fields.
- Also show folder breadcrumbs when adding files.
- Drag-drop upload of files directly into the folder view.


`0.1`_ (2017-06-20)
~~~~~~~~~~~~~~~~~~~

- Initial public version.

.. _django-imagefield: https://django-imagefield.readthedocs.io/
.. _django-tree-queries: https://github.com/matthiask/django-tree-queries/
.. _django-versatileimagefield: https://django-versatileimagefield.readthedocs.io/

.. _0.1: https://github.com/matthiask/django-cabinet/commit/4b8747afd
.. _0.2: https://github.com/matthiask/django-cabinet/compare/0.1...0.2
.. _0.3: https://github.com/matthiask/django-cabinet/compare/0.2...0.3
.. _0.4: https://github.com/matthiask/django-cabinet/compare/0.3...0.4
.. _0.5: https://github.com/matthiask/django-cabinet/compare/0.4...0.5
.. _0.6: https://github.com/matthiask/django-cabinet/compare/0.5...0.6
.. _0.7: https://github.com/matthiask/django-cabinet/compare/0.6...0.7
.. _0.8: https://github.com/matthiask/django-cabinet/compare/0.7...0.8
.. _0.9: https://github.com/matthiask/django-cabinet/compare/0.8...0.9
.. _0.10: https://github.com/matthiask/django-cabinet/compare/0.9...0.10
.. _0.11: https://github.com/matthiask/django-cabinet/compare/0.10...0.11
