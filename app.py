import os
import markdown2
from datetime import datetime
from functools import wraps
from flask import (Flask, render_template, request, redirect,
                   url_for, session, abort, flash, jsonify)
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'change-me-in-production')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///blog.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'admin123')

db = SQLAlchemy(app)

@app.context_processor
def inject_now():
    return {'now': datetime.utcnow()}


# ── Models ──────────────────────────────────────────────
class Post(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    title      = db.Column(db.String(200), nullable=False)
    slug       = db.Column(db.String(200), unique=True, nullable=False)
    summary    = db.Column(db.String(400), default='')
    body       = db.Column(db.Text, nullable=False)
    tag        = db.Column(db.String(50), default='随笔')
    published  = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @property
    def html(self):
        return markdown2.markdown(self.body, extras=['fenced-code-blocks', 'tables', 'strike'])

    @property
    def read_time(self):
        words = len(self.body.split())
        return max(1, round(words / 200))


def slugify(text):
    import re, unicodedata
    text = unicodedata.normalize('NFKD', text)
    text = re.sub(r'[^\w\s-]', '', text).strip().lower()
    return re.sub(r'[-\s]+', '-', text) or str(int(datetime.utcnow().timestamp()))


# ── Auth ────────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('logged_in'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated


# ── Public routes ────────────────────────────────────────
@app.route('/')
def index():
    tag = request.args.get('tag')
    q   = request.args.get('q', '').strip()
    posts = Post.query.filter_by(published=True)
    if tag:
        posts = posts.filter_by(tag=tag)
    if q:
        posts = posts.filter(Post.title.contains(q) | Post.body.contains(q))
    posts = posts.order_by(Post.created_at.desc()).all()
    tags  = db.session.query(Post.tag).filter_by(published=True).distinct().all()
    tags  = [t[0] for t in tags]
    return render_template('index.html', posts=posts, tags=tags,
                           active_tag=tag, query=q)


@app.route('/api/search')
def api_search():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    posts = Post.query.filter_by(published=True).filter(
        Post.title.contains(q) | Post.summary.contains(q) | Post.body.contains(q)
    ).order_by(Post.created_at.desc()).limit(8).all()
    return jsonify([{
        'title': p.title,
        'summary': p.summary or p.body[:80].replace('\n', ' ') + '…',
        'tag': p.tag,
        'slug': p.slug,
        'date': p.created_at.strftime('%Y-%m-%d'),
        'read_time': p.read_time,
    } for p in posts])


@app.route('/post/<slug>')
def post(slug):
    p = Post.query.filter_by(slug=slug, published=True).first_or_404()
    return render_template('post.html', post=p)


# ── Admin routes ─────────────────────────────────────────
@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        if request.form.get('password') == ADMIN_PASSWORD:
            session['logged_in'] = True
            return redirect(url_for('admin_dashboard'))
        flash('密码错误')
    return render_template('admin/login.html')


@app.route('/admin/logout')
def admin_logout():
    session.clear()
    return redirect(url_for('index'))


@app.route('/admin')
@login_required
def admin_dashboard():
    posts = Post.query.order_by(Post.created_at.desc()).all()
    return render_template('admin/dashboard.html', posts=posts)


@app.route('/admin/new', methods=['GET', 'POST'])
@login_required
def admin_new():
    if request.method == 'POST':
        title = request.form['title'].strip()
        slug  = slugify(title)
        # ensure unique slug
        base, n = slug, 1
        while Post.query.filter_by(slug=slug).first():
            slug = f'{base}-{n}'; n += 1
        p = Post(
            title     = title,
            slug      = slug,
            summary   = request.form.get('summary', '').strip(),
            body      = request.form['body'],
            tag       = request.form.get('tag', '随笔').strip(),
            published = 'published' in request.form,
        )
        db.session.add(p)
        db.session.commit()
        return redirect(url_for('admin_dashboard'))
    return render_template('admin/edit.html', post=None)


@app.route('/admin/edit/<int:pid>', methods=['GET', 'POST'])
@login_required
def admin_edit(pid):
    p = Post.query.get_or_404(pid)
    if request.method == 'POST':
        p.title     = request.form['title'].strip()
        p.summary   = request.form.get('summary', '').strip()
        p.body      = request.form['body']
        p.tag       = request.form.get('tag', '随笔').strip()
        p.published = 'published' in request.form
        db.session.commit()
        return redirect(url_for('admin_dashboard'))
    return render_template('admin/edit.html', post=p)


@app.route('/admin/delete/<int:pid>', methods=['POST'])
@login_required
def admin_delete(pid):
    p = Post.query.get_or_404(pid)
    db.session.delete(p)
    db.session.commit()
    return redirect(url_for('admin_dashboard'))


# ── Init ─────────────────────────────────────────────────
with app.app_context():
    db.create_all()
    if Post.query.count() == 0:
        sample = Post(
            title    = '欢迎来到我的博客',
            slug     = 'welcome',
            summary  = '这是第一篇示例文章，支持 Markdown 格式。',
            body     = '## 你好，世界\n\n这是一篇示例文章，支持 **Markdown** 格式。\n\n- 列表项 1\n- 列表项 2\n\n```python\nprint("Hello, Blog!")\n```\n',
            tag      = '随笔',
            published= True,
        )
        db.session.add(sample)
        db.session.commit()

if __name__ == '__main__':
    app.run(debug=True)
