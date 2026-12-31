"""Common first names, used to recognise people when the header gives no help.

Names that are also common places or words (Austin, Charlotte, Jordan, Paris, Grace, Will, Mark)
are left out on purpose, because they cause false positives in free text.
"""

COMMON_FIRST_NAMES = frozenset(
    """
    aaron abigail adam adrian ahmed aisha alan albert alejandro alex alexander alexandra alice
    alicia alison amanda amir amit amy ana andrea andrew angela anita ann anna anne anthony antonio
    ariel arthur ashley avi barbara benjamin bernard beth betty beverly brandon brenda brian bruce
    bryan caleb carl carlos carmen carol caroline catherine cathy cheryl chloe chris christian
    christina christine christopher cindy claire claudia colin craig cynthia daniel daniela danielle
    david deborah debra dennis derek diana diane diego dmitri donald donna dorothy douglas dylan
    edward eitan elena elizabeth ellen emily emma eric erica erik ethan eugene evan evelyn fatima
    felix fernando fiona frances francisco frederick gabriel gary george gerald gloria greg gregory
    hannah harold harry hassan heather helen henry howard ian ibrahim isaac isabel isabella ivan
    jack jacob jacqueline jaime james jamie jane janet janice jason javier jean jeff jeffrey jennifer
    jeremy jerry jesse jessica jim joan joe joel johannes john johnny jonathan jorge jose joseph
    joshua joyce juan judith judy julia julian julie justin karen karl katherine kathleen kathryn
    katie keith kelly kenneth kevin kim kimberly kyle larry laura lauren lawrence leah leonard leo
    liam linda lisa logan lori louis lucas lucia lucy luis luke lynn manuel marcus margaret maria
    marie marilyn mario marta martha martin mary matthew maya megan mei melanie melissa mia michael
    michelle miguel mike mohamed mohammed moshe muhammad nancy natalia natalie nathan nicholas nicole
    nikhil noah noam noa nora olga oliver olivia omar oscar pamela patricia patrick paul paula pedro
    peter philip philippe phillip pierre priya rachel rafael rahul ralph ramon raymond rebecca
    ricardo richard rita robert roberto robin roger ronald rosa roy russell ruth ryan samantha samuel
    sandra sanjay sara sarah scott sean sergio shai shannon sharon shira shirley simon sofia sophia
    sophie stephanie stephen steve steven stuart susan tamar tamara teresa theodore theresa thomas
    timothy tina todd tom tomer tony tyler uri valerie vanessa veronica victor victoria vincent
    vladimir walter wayne wei wendy william yael yaniv yitzhak yosef yuki yuval yusuf zachary zoe
    """.split()
)
