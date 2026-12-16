# EA Research Group — Django Website

This repository contains the Django website, editable administration and restricted team workspace for EA Research Group. It runs independently of the archived PHP site. The existing public design is retained, with the requested presentation corrections. Django handles page rendering, contact messages, newsletter subscriptions and survey responses.

Uses [Django 5.2 LTS](https://www.djangoproject.com/download/). Python 3.12 is recommended. SQLite is used locally; the supplied OVH configuration uses PostgreSQL, Gunicorn and Nginx.

## Run locally

From this folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
export DJANGO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_site
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Administration is at `/admin/`; the team login is at `/team/login/`. No accounts or passwords are shipped. A fresh checkout does not include a virtual environment, local database or administrator account. Follow the commands above to prepare them. The seed command adds the original website content without replacing later admin edits.

For an isolated preview, set `DJANGO_SQLITE_PATH` to a separate SQLite file while `DJANGO_DEBUG=1`, and leave `POSTGRES_DB` unset. Use the same environment for `migrate`, `seed_site`, `createsuperuser` and `runserver`; accounts belong to that selected database. The path override is ignored in production mode. For example, use `DJANGO_SQLITE_PATH=/tmp/earg-preview.sqlite3` and `runserver 127.0.0.1:8003`.

## Database updates after pulling changes

Some releases include new migrations or seeded content. After pulling such a release, run **both** commands against the database you intend to update:

```bash
export DJANGO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_site
```

`migrate` applies database schema changes. `seed_site` adds missing initial content without overwriting administrator edits. For production, use the saved production environment and the later-updates commands in [deploy/OVH_DEPLOY.md](deploy/OVH_DEPLOY.md). The partner page update adds the opportunity `Latest` flag, partner navigation and seeded `partner` ContentBlocks. Its migration branch is joined to the existing programs/donations migrations; run `migrate` without limiting it to a numbered migration so both branches and the merge migration are applied.

The `.env.example` file documents configuration. Django does **not** automatically read `.env`; export values in your shell or use the supplied systemd `EnvironmentFile` on OVH. `DJANGO_DEBUG=0` is the default and requires a secret key. Keep local debug mode off on the server.

## What administrators can change

| Admin section | Editable content |
| --- | --- |
| Content blocks | Existing page headings, paragraphs, button labels, links, logos, contact email, address and footer text. Filter by page or search the existing wording. The `contact` entries update both the About page and footer. Image slots support uploads. Keys and slot types are fixed to protect template wiring. |
| Hero slides | Update artwork, image crop position, accessible description and visibility; choose a slideshow display position. |
| Team members | Add or remove board, advisory and executive members; change names, roles, photos, biographies, links, order and visibility. |
| Navigation links | Add, remove, reorder or enable header, footer and social links. Programs link to their editable pages; event links remain under administrator control. |
| Publications | Blogs, newsletters and reports, including drafts, dates, authors, formatted content, cover images, gallery uploads and document links. |
| Opportunities | Descriptions, categories, dates, status, country, host, application links, publication and featured flags. |
| Founder story | Name, role, photo, ordered sections and formatted story content. |
| Events | Event text, date, place, image and registration link. The original empty page stays empty until events are published. |
| Surveys | Survey title and introduction, questions, options, required flags and scales. Responses preserve a snapshot of question wording. |
| Contact messages / subscribers / survey responses | View and manage submissions; export selected records as CSV. Contact messages support read/archive flags. Survey responses have a date-filtered statistics page with charts and a CSV column per question. |
| Donation payment settings | Configure test/live Paystack keys, donation page text, amounts and the activation switch. Donors cannot start checkout while disabled. |
| Donations | Read verified payment records and filtered live/test totals; export selected donations. Payment status is set by verified provider responses, not manual editing. |

Content blocks edit the existing layout's slots. Adding a new type of section or changing its structure still requires a template change. Adding people, slides, menu links, publications, opportunities, events, story sections and survey questions does not.

## Homepage slideshow and flyers

The homepage has **at most nine slides**. Editors can choose any display position from **1 to 9**, including one already occupied. Moving a slide inserts it at the chosen position and shifts the intervening slides while preserving their order. For example, moving image 7 to position 1 moves the previous images 1–6 to positions 2–7. No slide is discarded because its display position was taken.

Promotion flyers reuse five of the original slideshow images as fallback photographs, so adding a promotion never creates a tenth slide. Its fallback moves with it: removing, unpublishing or expiring a promotion restores its original photograph at its current display position. The nine-slide order is saved separately from these fallback identities, so the logo and every other original image can also be moved.

Hero slides in the admin include editable **All opportunities**, **All programs** and **All events** category flyers, initially assigned to positions **3**, **5** and **6**. They appear while their category has published, available content and lead to its listing. Upload a new image to that Hero slide to replace its category artwork. Closed or expired opportunities, past events and drafts are omitted from public promotions.

Programs and research projects use one **Image** for both their page and the homepage slideshow. Choose a **Homepage slideshow position** and save the form to select it; choose the blank option to remove its slideshow replacement. Assigned publishers can upload a missing image directly beside the position selector on a program/project card, then click **Save position**. A saved position remains selected after refreshing. URLs are generated automatically for new records, while existing URLs, project types and list order are preserved.

Opportunity, publication and event forms retain their optional **Homepage flyer** and **Show separately in homepage slideshow** controls. Occupied display positions are valid; the other slides shift automatically. Flyers display in full without cropping and open the selected record. A draft selection appears only after publishing review.

Assigned publishers can also select or remove promotions in the team workspace. Other assigned editors submit their selection and position with a draft for review. Restricted student accounts cannot change homepage promotions. Removing a promotion restores the original slide; it does not remove its content record or photo file.

Migration `0009` corrects the earlier `0007` removals by restoring the five known original photographs and assigning all nine fallback identities. Existing individual selections take priority, newest first with deterministic model/ID ordering, followed by category flyers in the remaining replacement capacity. When more than five individual records were previously selected, their selection flags are preserved but excess records remain unplaced until a promotion replacement is released. No content records or files are deleted. Custom uploaded images and footer branding are preserved. Fresh installations receive the same starting order during `seed_site`; repeated seeding preserves later edits, deletions and disabled choices. The slideshow order migration starts from the existing order and subsequent changes use insertion and shifting.

## Team accounts and access

In **Users**, create a normal active user. Leave **staff status** and **superuser status** unchecked for team members. Assign one or more groups:

| Group | Access |
| --- | --- |
| Team authors | Create publication/opportunity drafts and edit assigned publications/opportunities. |
| Team profiles | Edit an assigned person's name, photo, biography and profile link. Role, section and visibility stay under administrator control. |
| Assigned page editors | Edit only assigned page text/link/image slots and assigned hero images. Can reposition assigned hero images; cannot add or enable sections/slides. |
| Event editors | Create event drafts and edit assigned events. |
| Content publishers | Additional ability to publish assigned publications, opportunities and events. Combine with the relevant editing group. |
| Program editors | Create program/project drafts and manage assigned programs, projects and plant records in the custom workspace. |
| Plant editors | Add and edit plant records in an assigned repository; changes await publishing review. |
| Operations officers | Configure donations and view donation records. Requires **staff status**, with **superuser status** left off. |

For each record, set **Owner** to an individual or **Editor group** to a group. A model permission alone does not reveal other people's records. New team-created records belong to their creator. Unassigned existing/imported content remains administrator-only.

Administrators are active staff superusers. The `/admin/` area also admits Operations officers to payment configuration and read-only donation records only. Their team content permissions do not unlock other admin models. Other team members remain excluded even if marked as staff. Team members cannot change permissions, user accounts, content ownership, global menus or unrelated content by sending extra form fields or guessing record URLs. The workspace opens with permitted category panels: Programs, Publications, Opportunities, Events, Home and Page content. Open a category to manage its assigned records. Page content groups text, images and links by page, with 24 items per page; team profiles are available there. Exact word/phrase search covers assigned content, programs, projects and plant records, with excerpts and direct editing links. They can change their password in their workspace; administrators can reset passwords through Users.

### Student accounts limited to programs

In **Admin → Users**, add or edit a user and open **Student program access**. Keep **Active** checked and **Staff status** and **Superuser status** unchecked, then enable **Limit this account to selected programs**. Choose the allowed programs, for example **Research Capacity** or **Community Research**, and select whether the student may edit program details, edit/add projects, or edit/add plant records. All action permissions start switched off, so the selected programs are read-only until you explicitly enable an action. These controls are available when creating the user as well as later when changing the account. No group membership or separate content ownership is needed for this restricted access.

Students sign in at `/team/login/`. They see only their assigned program workspace and the allowed actions, with access to unrelated team sections and direct URLs blocked. A restricted account cannot publish; its changes follow the existing draft/review process. Leaving **Allowed programs** empty withholds all content access until assignment. The Users list shows assigned programs and can filter restricted accounts. Restriction overrides broader group permissions; turning it off restores the normal groups and ownership rules already assigned to the account. These settings do not grant access to Django admin.

Enable **Edit program details** and **Edit project details** only when needed. Saving a published program makes the program and all its descendant pages unavailable to visitors until a reviewer republishes it; saving a published project similarly hides that project and its plant pages until review. Students entering plant records do not need either of these permissions. Plant revisions preserve the previous approved public record until reviewed.

Without publishing permission, saving a publication/opportunity/event always makes it a draft, including previously published records. The editing screen explains this before saving. The administrator then reviews and republishes it. Live and pending copies are not stored separately.

## Programs and Community Research

Run `migrate` and `seed_site` after installing the updated requirements. The seed adds four editable program sections and connects the original placeholder menu links without replacing custom navigation or existing content:

- Mentorship and Fellowship
- Research Capacity
- Community Research
- Consultancy and Partnerships

The custom workspace follows **Programs → Open program → Open project**. Program and project lists show only names and Open buttons. Edit details, the image and homepage slideshow position are inside each workspace. Each general program has default artwork until an editor uploads its image; a specific project uses its own image. Public listings, menus, homepage promotions and the sitemap show a program only while it has at least one published project. Empty programs remain in the team workspace for preparation. A published repository counts as a project before its first plant record is added. Program/project access can be assigned by a superuser; plant access is managed in Django admin through the parent program/project, individual record assignment or restricted student program access.

The public collection is under `/programs/community-research/medicinal-plant-repository/`. Use **Add plant** inside the repository. Common and botanical names stay visible; local names, family, habitat, physical description, medicinal uses, cultivation, preparation, references and display order expand on demand. Habitat follows family, and cultivation comes before preparation. Historical safety notes are retained without becoming preparation instructions. Local names use language/name rows, including an Other option for unlisted languages and existing free text. Plant URLs are generated automatically and remain stable when the name changes. Existing ownership/group assignments remain intact and are not editable in the plant form. A plant can have up to three images in its saved gallery, including existing and pending photos; explicit removals make room for replacements. The public repository uses a searchable table with full-detail links and photo/habitat/description previews on the plant name, with common and language-specific names grouped under Other names. Saved-record views remain inside the team workspace and require the same assigned access as editing.

Every **Save plant** stores changes for review, including saves by a publisher. An authorized publisher uses **Publish all** from the repository workspace to publish its assigned draft records and saved revisions together. The operation is atomic: if a record fails validation, no record in the batch is published. Published text and galleries remain unchanged until publication. The parent program and project must also be published before visitors can see the records.

New plant photographs are automatically oriented, resized to a maximum edge of 1600 pixels, stripped of metadata and saved as WebP. The encoder adjusts quality and, when needed, dimensions to keep each stored image at or below 1,000,000 bytes (1 MB). The plant form does not show processing or file-limit prose. Add images repeatedly in one form, up to 20 files, 10 MB per source image and 25 MB total per save. Existing stored images are preserved. No schema migration or bulk photo conversion is needed for this editor update.

Plant photographs use permission-aware URLs. On an existing Nginx installation, add this **inside the HTTPS server block before the general `/media/` location**:

```nginx
location ^~ /media/research/plants/ {
    return 404;
}
```

This restriction is included in `deploy/nginx.conf`. It prevents direct media URLs bypassing draft/review visibility. Keep the existing VPS port **8002**, ACME webroot and other sites intact when adding the location; do not replace the running configuration with generic examples. Validate with `nginx -t` before reloading.

For plant image batches, the deployment example also raises the request size only for `/team/research/`. Apply this location to the existing EA HTTPS server block, retaining its upstream port:

```nginx
location ^~ /team/research/ {
    client_max_body_size 30m;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_pass http://127.0.0.1:8002;
}
```

Run `nginx -t` before reloading. This is a configuration change for a later deployment, not an automatic change to the live server.

## Donations and Operations Officer setup

Donations are disabled by default. The public Donate control is a native disabled button with no destination; direct checkout submissions are also rejected. `/donate/` displays an unavailable notice until a valid configuration is enabled.

1. An administrator creates an active user for the Operations Officer, enables **staff status**, leaves **superuser status** off, and assigns **Operations officers**.
2. The officer creates/activates EA's business profile on Paystack and requests international-card access. This approval happens with Paystack, not in Django.
3. In `/admin/website/donationsettings/`, the officer can save page text and payment details while donations remain disabled. Start in **Test** mode with matching `pk_test_...` / `sk_test_...` keys and its webhook signing secret.
4. The settings screen displays the full webhook URL, ending `/donate/webhook/`. Set it in the matching Paystack test/live dashboard. A local webhook needs a public HTTPS test tunnel; localhost alone is not reachable by Paystack.
5. Enable test donations and verify checkout, successful/failed payments and webhook delivery. Test mode is clearly labelled and its totals are separate from live donations.
6. On the HTTPS production installation with `DJANGO_DEBUG=0`, switch to the approved account's matching live keys/signing secret, then enable donations. Local debug mode cannot activate live payments. Ghana payments are charged in GHS; international cards require Paystack approval.

Keys are encrypted in the database and saved secrets never reappear in forms. Blank secret fields keep saved values; explicit clear controls remove them. **Preserve the production `DJANGO_SECRET_KEY` and back it up separately from the database.** During a deliberate rotation, configure `DJANGO_SECRET_KEY_FALLBACKS` with the previous key until saved configuration and pending payment snapshots have been re-encrypted/settled. Losing every applicable key makes encrypted credentials unreadable.

Checkout amounts use integer pesewas. For suggested amounts, `[5000, 10000, 25000]` means GHS 50, 100 and 250. Signed webhooks and server verification must match the saved reference, amount, currency and mode before confirming a donation. Repeated callbacks/webhooks do not create duplicate payments or receipts. Disabling donations stops new checkouts while genuine earlier payments can still reconcile.

The donor receives a private confirmation page. Optional confirmation emails require SMTP settings from `.env.example` or another configured delivery backend; console/file/dummy backends are not treated as delivery. Email failure never cancels a confirmed payment. The admin donation list provides separate live/test confirmed totals, date/status filters and CSV export. Payment settings, receipts and callbacks are excluded from indexing.

New payments must be tested with EA's actual Paystack test account and webhook delivery before live activation; automated tests use simulated provider responses and cannot establish merchant approval.

## Bring across the current database and uploads

The current production database and private PHP configuration are not in this checkout. The initial seed includes the content visible in the tracked HTML and the hero image manifest; it cannot invent existing publications, founder story content, messages or responses.

For an optional legacy import, the export helper remains with the old checkout at `earg-site/django/tools/export_legacy.php`; it is not part of this Django repository or its runtime. Copy that helper outside the web root on the **old PHP host**, then run it against the existing database helper:

```bash
umask 077
php export_legacy.php /home/earesearch/public_html/admin/includes/db.php > /private/path/legacy-export.json
```

Transfer that file privately to the new host. Run `seed_site` first, then:

```bash
.venv/bin/python manage.py import_legacy /private/path/legacy-export.json --dry-run
.venv/bin/python manage.py import_legacy /private/path/legacy-export.json
```

The importer is transactional, retains original slugs and timestamps, maps message statuses, imports gallery and founder sections, and supports re-running by legacy ID without duplicate records. A repeated import updates imported records from the export, so finish the final import before editing migrated records. Conflicting slugs or invalid values abort the import. Keep a backup before importing into a database already containing work.

Copy **all** original `assets/uploads/` and `assets/documents/` files from the old host into `static/assets/uploads/` and `static/assets/documents/`. These directories are ignored by Git, as they were in the PHP project. Legacy `assets/...` references are translated to Django's `/static/assets/...` URL. Run `collectstatic` after copying. New Django uploads go into `media/` and must be backed up separately. Delete or archive the private JSON export securely after verifying the migration.

Existing public `.php` page and API URLs remain available, including publication/opportunity query-string slugs. Clean URLs are also supported. Django never executes PHP; all these routes are served by Python.

## OVH deployment

Use [the complete Ubuntu 24.04 commands](deploy/OVH_DEPLOY.md) for the first deployment and later updates. For preserving old URLs and Search Console, see [the indexing guide](deploy/INDEXING.md).

The files in `deploy/` target a Linux OVH VPS or dedicated server with Python 3.12, PostgreSQL, Nginx and systemd. Adapt paths and domain names to your server. No deployment or domain change has been performed.

1. Create an `earg` service user, a PostgreSQL database and database user. Place this repository directly at `/srv/earg`, so that `/srv/earg/manage.py` exists. Create its virtual environment and install `requirements.lock`.
2. Create `/etc/earg.env` from `.env.example`. Supply your domain names, HTTPS origins, PostgreSQL credentials, `DJANGO_DEBUG=0`, and a random secret generated with `python3 -c 'import secrets; print(secrets.token_urlsafe(64))'`. Restrict this file's access; keep secrets out of Git.
3. Load the environment in a privileged deployment shell (`set -a`, `. /etc/earg.env`, `set +a`). From the repository root, run `manage.py migrate`, `manage.py seed_site`, the legacy import, `manage.py createsuperuser`, `manage.py collectstatic --noinput` and `manage.py check --deploy` using `.venv/bin/python`.
4. Create `media/` with ownership `earg:www-data` and permissions `2750`. Give Nginx read/traverse access to `staticfiles/` and `media/`. Keep the source code and virtual environment writable only by the deployment account; the service requires write access to `media/` only when using PostgreSQL.
5. Install `deploy/earg.service` under `/etc/systemd/system/`. Adjust paths if needed, then run `systemctl daemon-reload` and `systemctl enable --now earg`.
6. Obtain a TLS certificate for your domain. Adapt `deploy/nginx.conf` with that domain and certificate paths. Enable it in Nginx, run `nginx -t`, and reload Nginx. Gunicorn listens only on localhost; Nginx replaces the proxy headers Django trusts. Enable `DJANGO_TRUST_PROXY_IP=1` only with this setup. Apply normal host firewall rules for SSH, HTTP and HTTPS.
7. Verify public pages, uploads, admin/team sign-in and each account's assigned content on the OVH host before pointing the live domain at it. For the final transfer, pause editing on the PHP site, take a fresh export and upload copy, import, verify counts and switch DNS. Keep the PHP deployment and its database backup available for rollback.

Back up PostgreSQL and `media/`, retain legacy uploaded files, and monitor `journalctl -u earg` and Nginx logs. Public submission and team login throttles use shared database counters; the Nginx configuration also limits both login routes.

## Verification

```bash
export DJANGO_DEBUG=1
.venv/bin/python manage.py check
.venv/bin/python manage.py test website
```

Contact form submissions go to `/contact/send/` and appear under Contact messages in the admin. Email notifications are not configured yet; development uses Django’s console email backend.

The tests cover page rendering, editable content, draft visibility, assignment and group isolation, publishing restrictions, profile restrictions, CSRF, form validation, upload/link validation, request throttling, and transactional/idempotent imports. The existing CSS layout is retained with the requested founder-story spacing, contact visibility and survey control contrast corrections. Footer links use the company LinkedIn address, a non-clickable Facebook placeholder and the original YouTube URL. Browser comparison and a real production database import still need to be performed before cutover.
