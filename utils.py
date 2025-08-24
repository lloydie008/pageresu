from app import db
from models import Round, RoundParticipation, Score, Contestant, Category, Division
from sqlalchemy import func
import csv
import io
from datetime import datetime

def calculate_round_results(round_id):
    """Calculate total scores and rankings for a round"""
    round_obj = Round.query.get(round_id)
    if not round_obj:
        return False
    
    # Get all contestants participating in this round
    participations = RoundParticipation.query.filter_by(round_id=round_id).all()
    
    for participation in participations:
        # Calculate total weighted score for this contestant across all categories
        total_score = db.session.query(func.sum(Score.weighted_score)).filter_by(
            contestant_id=participation.contestant_id
        ).join(Score.round_category).filter_by(round_id=round_id).scalar() or 0.0
        
        participation.total_score = total_score
    
    db.session.commit()
    
    # Calculate rankings within each division
    divisions = Division.query.filter_by(is_active=True).all()
    
    for division in divisions:
        # Get participations for this division, ordered by total score
        division_participations = db.session.query(RoundParticipation).join(Contestant).filter(
            RoundParticipation.round_id == round_id,
            Contestant.division_id == division.id
        ).order_by(RoundParticipation.total_score.desc()).all()
        
        # Assign rankings
        for rank, participation in enumerate(division_participations, 1):
            participation.rank = rank
    
    db.session.commit()
    return True

def advance_contestants(round_id, top_n):
    """Advance top N contestants from each division to the next round"""
    current_round = Round.query.get(round_id)
    if not current_round:
        return False
    
    # Find or create next round
    next_round = Round.query.filter_by(round_number=current_round.round_number + 1).first()
    if not next_round:
        return False
    
    divisions = Division.query.filter_by(is_active=True).all()
    
    for division in divisions:
        # Get top N contestants from this division
        top_contestants = db.session.query(RoundParticipation).join(Contestant).filter(
            RoundParticipation.round_id == round_id,
            Contestant.division_id == division.id,
            RoundParticipation.rank <= top_n
        ).all()
        
        # Add them to next round
        for participation in top_contestants:
            # Check if already in next round
            existing = RoundParticipation.query.filter_by(
                round_id=next_round.id,
                contestant_id=participation.contestant_id
            ).first()
            
            if not existing:
                next_participation = RoundParticipation(
                    round_id=next_round.id,
                    contestant_id=participation.contestant_id,
                    advanced_from_previous=True
                )
                db.session.add(next_participation)
    
    db.session.commit()
    return True

def export_to_csv(round_id, division_id=None):
    """Export round results to CSV format"""
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Get round info
    round_obj = Round.query.get(round_id)
    if not round_obj:
        return ""
    
    # Write header
    writer.writerow([f"Results for {round_obj.name}"])
    writer.writerow([f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"])
    writer.writerow([])
    
    # Get results
    query = db.session.query(RoundParticipation).join(Contestant).filter(
        RoundParticipation.round_id == round_id
    )
    
    if division_id:
        query = query.filter(Contestant.division_id == division_id)
    
    results = query.order_by(Contestant.division_id, RoundParticipation.rank).all()
    
    if results:
        # Write column headers
        writer.writerow(['Rank', 'Contestant Number', 'Contestant Name', 'Division', 'Total Score'])
        
        # Write data
        for result in results:
            division_name = result.contestant.division.name
            contestant_number = f"{division_name} #{result.contestant.number}"
            
            writer.writerow([
                result.rank,
                contestant_number,
                result.contestant.name,
                division_name,
                f"{result.total_score:.2f}"
            ])
    
    return output.getvalue()

def export_to_pdf(round_id, division_id=None):
    """Export round results to PDF format using WeasyPrint"""
    try:
        from weasyprint import HTML, CSS
        from weasyprint.text.fonts import FontConfiguration
    except ImportError:
        # Fallback if WeasyPrint is not available
        return export_to_csv(round_id, division_id).encode('utf-8')
    
    # Get round info
    round_obj = Round.query.get(round_id)
    if not round_obj:
        return b""
    
    # Get results
    query = db.session.query(RoundParticipation).join(Contestant).filter(
        RoundParticipation.round_id == round_id
    )
    
    if division_id:
        query = query.filter(Contestant.division_id == division_id)
        division_name = Division.query.get(division_id).name
        title = f"Results for {round_obj.name} - {division_name} Division"
    else:
        title = f"Results for {round_obj.name}"
    
    results = query.order_by(Contestant.division_id, RoundParticipation.rank).all()
    
    # Generate HTML
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>{title}</title>
        <style>
            body {{ font-family: Arial, sans-serif; margin: 20px; }}
            .header {{ text-align: center; margin-bottom: 30px; }}
            .header h1 {{ color: #333; margin-bottom: 10px; }}
            .header p {{ color: #666; }}
            table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
            th, td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
            th {{ background-color: #f5f5f5; font-weight: bold; }}
            tr:nth-child(even) {{ background-color: #f9f9f9; }}
            .division-header {{ background-color: #e9ecef; font-weight: bold; }}
            @media print {{
                body {{ margin: 0; }}
                .no-print {{ display: none; }}
            }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>{title}</h1>
            <p>Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        </div>
        
        <table>
            <thead>
                <tr>
                    <th>Rank</th>
                    <th>Contestant Number</th>
                    <th>Contestant Name</th>
                    <th>Division</th>
                    <th>Total Score</th>
                </tr>
            </thead>
            <tbody>
    """
    
    current_division = None
    for result in results:
        division_name = result.contestant.division.name
        contestant_number = f"{division_name} #{result.contestant.number}"
        
        # Add division header if changed
        if current_division != division_name and not division_id:
            html_content += f"""
                <tr class="division-header">
                    <td colspan="5">{division_name} Division</td>
                </tr>
            """
            current_division = division_name
        
        html_content += f"""
            <tr>
                <td>{result.rank}</td>
                <td>{contestant_number}</td>
                <td>{result.contestant.name}</td>
                <td>{division_name}</td>
                <td>{result.total_score:.2f}</td>
            </tr>
        """
    
    html_content += """
            </tbody>
        </table>
    </body>
    </html>
    """
    
    # Generate PDF
    try:
        font_config = FontConfiguration()
        html = HTML(string=html_content)
        css = CSS(string="""
            @page { 
                size: A4; 
                margin: 1cm; 
            }
        """, font_config=font_config)
        
        pdf = html.write_pdf(stylesheets=[css], font_config=font_config)
        return pdf
    except Exception as e:
        # Fallback to CSV if PDF generation fails
        print(f"PDF generation failed: {e}")
        return export_to_csv(round_id, division_id).encode('utf-8')
