"""WordPress (/api/v1/wordpress): teste de conexão por blog (multi-blogs)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.routers.auth import user_id_de, usuario_atual
from backend.core import wordpress_publisher
from backend.core.database import Blog, Usuario, get_db

router = APIRouter(prefix="/wordpress", tags=["wordpress"])


def _blog_do_dono(db: Session, blog_id: int, uid: str) -> Blog:
    blog = db.scalars(select(Blog).where(Blog.id == blog_id, Blog.user_id == uid)).first()
    if blog is None:
        raise HTTPException(status_code=404, detail="Blog não encontrado")
    return blog


@router.get("/status/{blog_id}")
def status(
    blog_id: int,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    # HOTFIX 0.6.11: a conexão é do blog, não global — cada conta/blog tem o
    # seu próprio WordPress (fim do credencial em `configuracoes`).
    blog = _blog_do_dono(db, blog_id, user_id_de(usuario))
    return wordpress_publisher.credenciais_blog_presentes(blog)


@router.post("/testar/{blog_id}")
def testar(
    blog_id: int,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_atual),
) -> dict:
    blog = _blog_do_dono(db, blog_id, user_id_de(usuario))
    estado = wordpress_publisher.credenciais_blog_presentes(blog)
    if not estado["configurado"]:
        return {
            "ok": False,
            "detail": "Credenciais não configuradas — informe URL, usuário e Senha de Aplicativo em Blogs → Editar este blog.",
        }
    return {**wordpress_publisher.testar_conexao_blog(blog), **estado}